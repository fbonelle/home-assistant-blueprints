# SPDX-License-Identifier: GPL-3.0-only
"""Native Home Assistant tests of the device watch blueprint.

Devices are plain states attached to real config entries and devices. The memory is a real Local
To-do list stored in the temporary configuration directory, so that a restart is a second instance
that reads the same file. Only the notification target is a recording service. One clock drives the
event loop timers (the pause before the second look) and the wall clock read by the templates.
"""
import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio

from homeassistant import core, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, PLATFORM_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    device_registry as dr, entity as entity_helper, entity_registry as er, event as event_helper,
    label_registry as lr)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent
BP = ROOT / 'blueprints/automation/device_watch/device_watch.yaml'
EXAMPLES = ROOT / 'examples/device_watch'
MEMORY = 'todo.unreachable_devices'
AUTOMATION = 'automation.device_watch_house'
# 08:00 in Paris.
START = datetime(2026, 12, 9, 7, 0, tzinfo=UTC).timestamp()

# device: (integration entry, title of the entry, model, device it is behind, kind, entities)
DEVICES = {
    'Remote': ('zha', 'Zigbee', 'TS004F', None, None, ['sensor.remote_battery', 'event.remote_action']),
    'Smoke detector': ('zha', 'Zigbee', 'HS1SA', None, None, ['binary_sensor.smoke']),
    'Leak sensor': ('zha', 'Zigbee', None, None, None, ['binary_sensor.leak']),
    'Water timer': ('mqtt', 'MQTT', 'WT-02', None, None, ['sensor.timer_battery']),
    'Channel 1': ('mqtt', 'MQTT', 'WT-02', 'Water timer', None, ['valve.channel_1']),
    'Channel 2': ('mqtt', 'MQTT', 'WT-02', 'Water timer', None, ['valve.channel_2']),
    'Lamp': ('mqtt', 'MQTT', 'L1', None, None, ['light.lamp']),
    'Towel dryer': ('overkiz', 'Heating cloud', 'TD', None, None, ['climate.towel_dryer', 'sensor.towel_power']),
    'Water heater': ('overkiz', 'Heating cloud', 'WH', None, None, ['water_heater.tank']),
    'Rain gauge': ('weather', 'Garden', 'RG', None, None, ['sensor.rain']),
    'Wind gauge': ('weather', 'Garden', 'WG', None, None, ['sensor.wind']),
    'Garden service': ('weather', 'Garden', None, None, 'service', ['update.garden']),
    'Clock': ('cast', 'Google Cast', 'Smart Clock', None, None, ['media_player.clock']),
    'Display': ('esphome', 'Display', 'ESP32', None, None, ['sensor.display_uptime']),
    'Router': ('router', 'Router', 'R1', None, None, ['sensor.router_uptime']),
    'Phone': ('router', 'Router', None, 'Router', None, ['device_tracker.phone', 'sensor.phone_band']),
    'Forecast': ('met', 'Forecast', None, None, 'service', ['sensor.forecast']),
}


class DeviceEnv:
    async def setup(self, path, overrides=None, start=START, silent=(), manual_clock=True):
        self.path, self.overrides = path, overrides
        self.hass = core.HomeAssistant(str(path))
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config.async_set_time_zone('Europe/Paris')
        loader.async_setup(self.hass)
        assert await async_load_base_functionality(self.hass)
        self._clock(start)
        # The to-do panel depends on the HTTP server; it is not needed to call the to-do services.
        self.hass.config.components.add('http')
        todo_entry = ConfigEntry(domain='local_todo', entry_id='entry_local_todo', title='Unreachable devices',
                                 version=1, minor_version=1, source='user', unique_id='unreachable_devices',
                                 data={'todo_list_name': 'Unreachable devices', 'storage_key': 'unreachable_devices'},
                                 options={}, discovery_keys={}, subentries_data=None)
        self.hass.config_entries._entries[todo_entry.entry_id] = todo_entry
        assert await self.hass.config_entries.async_setup(todo_entry.entry_id)
        await self.drain()
        assert self.hass.states.get(MEMORY) is not None
        assert await async_setup_component(self.hass, 'persistent_notification', {})
        assert await async_setup_component(self.hass, 'system_log', {})
        self.sent = []
        self.failing = False

        async def record(call):
            if self.failing:
                raise HomeAssistantError('phone unreachable')
            self.sent.append((call.data['title'], call.data['message']))
        self.hass.services.async_register('notify', 'mobile_app_example_phone', record)
        self._registries()
        for name in DEVICES:
            self.set(name, 'unavailable' if name in silent else 'on')
        target = path / 'blueprints/automation/fbonelle/device_watch.yaml'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(BP.read_text())
        config = load_yaml(str(EXAMPLES / 'automations.yaml'))
        config[0]['use_blueprint']['input'].update(overrides or {})
        if manual_clock:
            # Keep the production trigger, but drive the checks explicitly in the tests.
            import homeassistant.components.homeassistant.triggers.time_pattern as pattern
            self.patches.append(patch.object(pattern, 'async_track_time_change', lambda *a, **kw: lambda: None))
            self.patches[-1].start()
        assert await async_setup_component(self.hass, 'automation', {'automation': config})
        await self.hass.async_start()
        await self.drain()
        self.auto = self.hass.data['automation'].get_entity(AUTOMATION)
        assert self.auto and self.hass.states.get(AUTOMATION).state == 'on'
        return self

    # ------------------------------------------------------------------ clock
    def _clock(self, start):
        """One offset moves the loop timers and the wall clock together."""
        self.wall = start
        loop_time = self.hass.loop.time
        self.offset = 0.0
        self.micro = 0

        def wall():
            # Strictly increasing state times, as in a real event loop.
            self.micro += 1
            return self.wall + self.offset + self.micro / 1_000_000
        self.hass.loop.time = lambda: loop_time() + self.offset
        self.patches = [
            patch.object(dt_util, 'utcnow', lambda: datetime.fromtimestamp(wall(), UTC)),
            patch.object(dt_util, 'now', lambda time_zone=None: datetime.fromtimestamp(
                wall(), time_zone or dt_util.get_default_time_zone())),
            patch.object(core, 'time', SimpleNamespace(time=wall)),
            patch.object(entity_helper, 'timer', wall),
            patch.object(event_helper, 'time_tracker_utcnow', lambda: datetime.fromtimestamp(wall(), UTC)),
            patch.object(event_helper, 'time_tracker_timestamp', wall),
        ]
        for p in self.patches:
            p.start()

    async def wait(self, minutes):
        self.offset += minutes * 60
        await self.drain()

    async def drain(self):
        for _ in range(80):
            await asyncio.sleep(0)

    async def check(self, manual=False, during=None):
        """One check. `during` runs in the pause before the second look, when there is one."""
        variables = {'trigger': {'platform': None}} if manual else {
            'trigger': {'id': '0', 'platform': 'time_pattern'}}
        run = self.hass.async_create_task(self.auto.async_trigger(variables, skip_condition=True))
        await self.drain()
        self.paused = not run.done()
        if self.paused:
            if during:
                during()
                await self.drain()
            await self.wait(2.1)
        await run

    # ------------------------------------------------------------------ registries and states
    def _registries(self):
        entities, devices = er.async_get(self.hass), dr.async_get(self.hass)
        self.ids = {}
        for name, (domain, title, model, via, kind, entity_ids) in DEVICES.items():
            entry = self.hass.config_entries._entries.get(f'entry_{domain}')
            if entry is None:
                entry = ConfigEntry(domain=domain, entry_id=f'entry_{domain}', title=title, version=1,
                                    minor_version=1, data={}, options={}, source='user', discovery_keys={},
                                    unique_id=f'entry_{domain}', subentries_data=None,
                                    state=ConfigEntryState.LOADED)
                self.hass.config_entries._entries[entry.entry_id] = entry
            device = devices.async_get_or_create(
                config_entry_id=entry.entry_id, identifiers={(domain, name)}, name=name, model=model,
                manufacturer='Fictional', entry_type=dr.DeviceEntryType.SERVICE if kind else None)
            self.ids[name] = device.id
            if via:
                devices.async_update_device(device.id, via_device_id=self.ids[via])
            for entity_id in entity_ids:
                platform, object_id = entity_id.split('.')
                created = entities.async_get_or_create(platform, domain, entity_id, config_entry=entry,
                                                       suggested_object_id=object_id, device_id=device.id)
                assert created.entity_id == entity_id

    def set(self, name, value, only=None):
        for entity_id in DEVICES[name][5]:
            if only is None or entity_id == only:
                self.hass.states.async_set(entity_id, value)

    def fall(self, *names):
        for name in names:
            self.set(name, 'unavailable')

    def rise(self, *names):
        for name in names:
            self.set(name, 'on')

    async def items(self):
        response = await self.hass.services.async_call(
            'todo', 'get_items', {'entity_id': MEMORY, 'status': ['needs_action', 'completed']},
            blocking=True, return_response=True)
        return response[MEMORY]['items']

    async def names(self):
        return sorted(i['summary'].split(' — ')[0] for i in await self.items())

    def notices(self):
        from homeassistant.components.persistent_notification import DOMAIN
        return list(self.hass.data.get(DOMAIN, {}).values())

    async def restart(self, silent=(), off=1):
        """Stop Home Assistant, then start it again: every silent device gets a fresh time."""
        now = self.wall + self.offset
        await self.close()
        return await DeviceEnv().setup(self.path, self.overrides, start=now + off * 60, silent=silent)

    async def close(self):
        await self.hass.async_stop()
        for p in reversed(self.patches):
            p.stop()


@pytest_asyncio.fixture
async def env(tmp_path):
    e = await DeviceEnv().setup(tmp_path)
    try:
        yield e
    finally:
        await e.close()


async def make(tmp_path, **kw):
    return await DeviceEnv().setup(tmp_path, **kw)


async def test_native_schema_example_and_defaults(env):
    bp = Blueprint(load_yaml(str(BP)), expected_domain='automation', schema=AUTOMATION_BLUEPRINT_SCHEMA)
    assert bp.name == 'Device watch — ' + (ROOT / 'src/device_watch/VERSION').read_text().strip()
    for example in load_yaml(str(EXAMPLES / 'automations.yaml')):
        args = BlueprintInputs(bp, example)
        args.validate()
        PLATFORM_SCHEMA(args.async_substitute())
    minimal = BlueprintInputs(bp, {'use_blueprint': {'path': 'x.yaml', 'input': {'memory': MEMORY}}})
    minimal.validate()
    defaults = minimal.async_substitute()['variables']
    assert defaults['delay_minutes'] == 30 and defaults['include_services'] is False
    assert defaults['excluded_integrations'] == ['androidtv_remote', 'apple_tv', 'browser_mod', 'cast', 'dlna_dmr',
                                                 'icloud', 'icloud3', 'mobile_app']
    assert defaults['watched_integrations'] == []


async def test_a_device_is_reported_once_then_its_return(env):
    await env.check()
    assert not env.paused and env.sent == [] and await env.items() == []
    env.fall('Remote')
    await env.wait(29)
    await env.check()
    assert env.sent == [], 'the delay has not passed'
    await env.wait(1)
    await env.check()
    assert env.sent == [('🔴 Unreachable devices (1)', '• Remote — TS004F, Zigbee — since 08:00')]
    items = await env.items()
    assert [(i['summary'], i['status']) for i in items] == [
        ('Remote — TS004F, Zigbee — since 2026-12-09 08:00', 'needs_action')]
    assert items[0]['description'] == f'device_watch:{env.ids["Remote"]} {int(START // 60)}'
    for _ in range(3):
        await env.wait(15)
        await env.check()
        assert not env.paused, 'nothing changed: no second look'
    assert len(env.sent) == 1
    env.rise('Remote')
    await env.check()
    title, message = env.sent[-1]
    assert title == '🟢 Devices back (1)' and message.startswith('• Remote — unreachable for 1 h ')
    assert await env.items() == [] and len(env.sent) == 2
    env.fall('Remote')
    await env.wait(31)
    await env.check()
    assert len(env.sent) == 3, 'a device that fails again is reported again'


async def test_a_device_with_one_entity_left_is_not_silent(env):
    env.set('Remote', 'unavailable', only='sensor.remote_battery')
    await env.wait(120)
    await env.check()
    assert env.sent == []
    # « unknown » is a normal state for a button that was never pressed.
    env.set('Remote', 'unknown', only='event.remote_action')
    await env.wait(120)
    await env.check()
    assert env.sent == []


async def test_what_is_left_out(env):
    env.fall('Clock', 'Phone', 'Forecast', 'Garden service')
    await env.wait(240)
    await env.check()
    assert env.sent == [] and await env.items() == []


async def test_exclusions_are_settings(tmp_path):
    env = await make(tmp_path, overrides={'excluded_integrations': ['MQTT'], 'include_services': True})
    try:
        env.fall('Clock', 'Forecast', 'Lamp', 'Phone')
        await env.wait(31)
        await env.check()
        assert [line.split(' — ')[0] for line in env.sent[0][1].split('\n')] == ['• Clock', '• Forecast']
    finally:
        await env.close()


async def test_excluded_devices_and_labels(tmp_path):
    env = await make(tmp_path)
    label = lr.async_get(env.hass).async_create('Seasonal')
    dr.async_get(env.hass).async_update_device(env.ids['Smoke detector'], labels={label.label_id})
    remote = env.ids['Remote']
    await env.close()
    env = await make(tmp_path, overrides={'excluded_labels': [label.label_id], 'excluded_devices': [remote]})
    try:
        # The registries are read back from the disk: same identifiers, same label.
        assert env.ids['Remote'] == remote
        env.fall('Remote', 'Smoke detector', 'Leak sensor')
        await env.wait(31)
        await env.check()
        assert await env.names() == ['Leak sensor']
        # Excluded after it was reported: it leaves the list without a word.
        dr.async_get(env.hass).async_update_device(env.ids['Leak sensor'], labels={label.label_id})
        await env.check()
        assert await env.items() == [] and len(env.sent) == 1
    finally:
        await env.close()


async def test_the_devices_behind_a_silent_one_are_counted(env):
    env.fall('Water timer', 'Channel 1', 'Channel 2')
    await env.wait(31)
    await env.check()
    assert env.sent == [('🔴 Unreachable devices (1)', '• Water timer — WT-02, MQTT — since 08:00 (and 2 behind it)')]
    # The device is back while one of its channels is not: that one is an outage of its own.
    env.rise('Water timer', 'Channel 2')
    await env.check()
    assert env.sent[1][1] == '• Channel 1 — WT-02, MQTT — since 08:00'
    assert env.sent[2][0] == '🟢 Devices back (1)' and env.sent[2][1].startswith('• Water timer — ')
    assert await env.names() == ['Channel 1']


async def test_a_whole_integration_is_one_line(env):
    # A service of the same integration still responds: it says nothing of the devices.
    env.fall('Rain gauge')
    await env.wait(5)
    env.fall('Wind gauge')
    await env.wait(26)
    await env.check()
    assert env.sent == [], 'the delay starts when the last device falls'
    await env.wait(5)
    await env.check()
    assert env.sent == [('🔴 Unreachable devices (1)', '• Garden — whole integration, 2 devices — since 08:05')]
    assert (await env.items())[0]['description'].startswith('device_watch:entry:entry_weather ')
    env.rise('Wind gauge')
    await env.check()
    assert [t for t, _ in env.sent[1:]] == ['🔴 Unreachable devices (1)', '🟢 Devices back (1)']
    assert env.sent[1][1].startswith('• Rain gauge — RG, Garden — since ')
    assert env.sent[2][1].startswith('• Garden — unreachable for ')
    assert await env.names() == ['Rain gauge']


async def test_an_integration_that_is_not_loaded_is_down(env):
    env.hass.config_entries._entries['entry_weather']._async_set_state(
        env.hass, ConfigEntryState.SETUP_RETRY, 'no answer')
    env.fall('Rain gauge', 'Wind gauge', 'Garden service')
    await env.wait(31)
    await env.check()
    assert env.sent[0][1] == '• Garden — whole integration, 2 devices — since 08:00'


async def test_an_integration_with_one_device_reads_as_that_device(env):
    env.fall('Display')
    await env.wait(31)
    await env.check()
    # The entry has the name of the device: it is not repeated.
    assert env.sent[0][1] == '• Display — ESP32 — since 08:00'


async def test_an_integration_watched_elsewhere_is_silent(env):
    env.fall('Towel dryer', 'Water heater')
    await env.wait(31)
    await env.check()
    assert env.sent == []
    items = await env.items()
    assert [(i['summary'], i['status']) for i in items] == [
        ('Heating cloud — whole integration, 2 devices — since 2026-12-09 08:00', 'completed')]
    env.rise('Towel dryer', 'Water heater')
    await env.check()
    assert env.sent == [] and await env.items() == []
    # A single device that fails while the others respond is not an outage of the integration.
    env.fall('Water heater')
    await env.wait(31)
    await env.check()
    assert env.sent[0][1].startswith('• Water heater — WH, Heating cloud — since ')


async def test_a_watched_integration_with_one_device_is_silent_too(tmp_path):
    env = await make(tmp_path, overrides={'watched_integrations': ['ESPHome']})
    try:
        env.fall('Display', 'Lamp')
        await env.wait(31)
        await env.check()
        assert [m.split(' — ')[0] for _, m in env.sent] == ['• Lamp']
        assert {(i['summary'], i['status']) for i in await env.items()} == {
            ('Display — whole integration, 1 device — since 2026-12-09 08:00', 'completed'),
            ('Lamp — L1, MQTT — since 2026-12-09 08:00', 'needs_action')}
        env.rise('Display')
        await env.check()
        assert len(env.sent) == 1 and await env.names() == ['Lamp']
    finally:
        await env.close()


async def test_devices_that_come_back_one_after_the_other(env):
    """The integration is back for a few seconds when the check runs: its last devices follow."""
    env.fall('Towel dryer', 'Water heater')
    await env.wait(29)
    env.rise('Towel dryer')
    await env.wait(1.5)
    await env.check(during=lambda: env.rise('Water heater'))
    assert env.paused and env.sent == [] and await env.items() == []


async def test_a_reported_device_keeps_its_line_when_its_integration_falls(env):
    env.fall('Water heater')
    await env.wait(31)
    await env.check()
    env.fall('Towel dryer')
    await env.wait(31)
    await env.check()
    assert len(env.sent) == 1 and await env.names() == ['Heating cloud', 'Water heater']
    env.rise('Towel dryer')
    await env.check()
    assert len(env.sent) == 1 and await env.names() == ['Water heater'], 'it did not come back'


async def test_restart_keeps_the_outages_and_forgets_no_return(env, tmp_path):
    env.fall('Remote', 'Smoke detector')
    await env.wait(31)
    await env.check()
    assert env.sent[0][1] == '• Remote — TS004F, Zigbee — since 08:00\n• Smoke detector — HS1SA, Zigbee — since 08:00'
    second = await env.restart(silent=['Remote'])
    try:
        # Still silent, with a fresh time: neither new nor back.
        await second.check()
        assert second.sent[0][0] == '🟢 Devices back (1)' and second.sent[0][1].startswith('• Smoke detector — ')
        assert len(second.sent) == 1 and await second.names() == ['Remote']
        await second.wait(40)
        await second.check()
        assert len(second.sent) == 1
        await second.check(manual=True)
        assert second.sent[-1] == ('🔴 Unreachable devices (1)', '• Remote — TS004F, Zigbee — since 08:00')
    finally:
        env.close = second.close


async def test_states_that_settle_after_a_start(env):
    env.fall('Remote')
    await env.wait(31)
    await env.check()
    # Just started: « unknown » for a moment, then silent again. It never came back.
    env.set('Remote', 'unknown')
    await env.check(during=lambda: env.fall('Remote'))
    assert env.paused and len(env.sent) == 1 and await env.names() == ['Remote']
    # No state at all yet.
    for entity_id in DEVICES['Remote'][5]:
        env.hass.states.async_remove(entity_id)
    await env.check()
    assert len(env.sent) == 1 and await env.names() == ['Remote']


async def test_a_checked_item_comes_back_silently(env):
    env.fall('Remote', 'Lamp')
    await env.wait(31)
    await env.check()
    remote = next(i for i in await env.items() if i['summary'].startswith('Remote'))
    await env.hass.services.async_call('todo', 'update_item', {
        'entity_id': MEMORY, 'item': remote['uid'], 'status': 'completed'}, blocking=True)
    await env.check(manual=True)
    assert env.sent[-1][1].startswith('• Lamp — ') and 'Remote' not in env.sent[-1][1]
    env.rise('Remote')
    await env.check()
    assert len(env.sent) == 2 and await env.names() == ['Lamp']


async def test_deleted_devices_and_items_added_by_hand(env):
    await env.hass.services.async_call('todo', 'add_item', {'entity_id': MEMORY, 'item': 'Buy a plug'}, blocking=True)
    env.fall('Remote')
    await env.wait(31)
    await env.check()
    dr.async_get(env.hass).async_remove_device(env.ids['Remote'])
    await env.drain()
    await env.check()
    assert len(env.sent) == 1 and await env.names() == ['Buy a plug']


async def test_a_disabled_device_or_integration_leaves_the_list(env):
    env.fall('Remote', 'Rain gauge', 'Wind gauge')
    await env.wait(31)
    await env.check()
    assert await env.names() == ['Garden', 'Remote']
    entities = er.async_get(env.hass)
    for name in ['Remote', 'Rain gauge', 'Wind gauge', 'Garden service']:
        for entity_id in DEVICES[name][5]:
            entities.async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.USER)
            env.hass.states.async_remove(entity_id)
    await env.drain()
    await env.check()
    assert len(env.sent) == 1 and await env.items() == []


async def test_a_failed_notification_is_sent_again(env):
    env.failing = True
    env.fall('Remote')
    await env.wait(31)
    await env.check()
    assert env.sent == [] and await env.items() == []
    env.failing = False
    await env.wait(15)
    await env.check()
    assert len(env.sent) == 1 and await env.names() == ['Remote']


async def test_variables_of_the_actions(tmp_path):
    probe = [{'action': 'notify.mobile_app_example_phone', 'data': {
        'title': "{{ device_new | map(attribute='id') | list }} {{ device_count }} {{ device_all | count }}",
        'message': "{{ device_new[0].name }}|{{ device_new[0].details }}|{{ device_new[0].whole }}|{{ device_new[0].more }}"}}]
    back = [{'action': 'notify.mobile_app_example_phone', 'data': {
        'title': '{{ device_count }}', 'message': '{{ device_back[0].name }}|{{ device_back[0].minutes }}'}}]
    env = await make(tmp_path, overrides={'alert_actions': probe, 'recovery_actions': back})
    try:
        env.fall('Remote')
        await env.wait(31)
        await env.check()
        env.fall('Lamp')
        await env.wait(31)
        await env.check()
        assert env.sent[0] == (f"['{env.ids['Remote']}'] 1 1", 'Remote|TS004F, Zigbee|False|0')
        assert env.sent[1] == (f"['{env.ids['Lamp']}'] 2 2", 'Lamp|L1, MQTT|False|0')
        env.rise('Lamp')
        await env.check()
        assert env.sent[2] == (1, 'Lamp|35')
    finally:
        await env.close()


async def test_names_given_by_the_user_and_older_outages(env):
    dr.async_get(env.hass).async_update_device(env.ids['Leak sensor'], name_by_user='Kitchen <leak>')
    env.fall('Leak sensor')
    await env.wait(17 * 60)
    await env.check()
    # Neither model nor « None »; the day is given once it is another one.
    assert env.sent[0][1] == '• Kitchen <leak> — Zigbee — since 2026-12-09 08:00'
    await env.wait(26 * 60)
    env.rise('Leak sensor')
    await env.check()
    assert env.sent[1][1] == '• Kitchen <leak> — unreachable for 1 d 19 h'


async def test_manual_run_with_nothing_to_report(env):
    await env.check(manual=True)
    assert env.sent == []


@pytest.mark.parametrize('overrides, text', [
    ({'memory': 'todo.missing'}, 'local to-do list'),
    ({'delay_minutes': 2}, 'between 5 and 1440'),
    ({'excluded_integrations': 'cast'}, 'not a list'),
])
async def test_invalid_configuration_changes_nothing(tmp_path, overrides, text):
    env = await make(tmp_path, overrides=overrides)
    try:
        env.fall('Remote')
        await env.wait(31)
        await env.check()
        assert env.sent == [] and [text in n['message'] for n in env.notices()] == [True]
        assert await env.items() == []
    finally:
        await env.close()


async def test_real_trigger_every_quarter_of_an_hour(tmp_path):
    env = await make(tmp_path, manual_clock=False)
    try:
        env.fall('Remote')
        for _ in range(50):
            await env.wait(1)
        assert env.sent == [('🔴 Unreachable devices (1)', '• Remote — TS004F, Zigbee — since 08:00')]
    finally:
        await env.close()
