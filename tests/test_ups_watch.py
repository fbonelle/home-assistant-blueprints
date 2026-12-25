# SPDX-License-Identifier: GPL-3.0-only
"""Native Home Assistant tests of the UPS watch blueprint.

The UPS sensors are plain states attached to a real NUT config entry and device; the app events
are fired on the real event bus as the Network UPS Tools app fires them. Only the notification
script, the Supervisor restart and the saving of the helpers are recording services. One clock
drives the event loop timers (delays, waits, the check of every minute) and the wall clock read by
the templates, so that minutes of UPS life run in milliseconds. A restart of Home Assistant is a
second instance that receives only what the first one keeps on disk: the content of the helper.
"""
import asyncio
import logging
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
    device_registry as dr, entity as entity_helper, entity_registry as er, event as event_helper)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent
BP = ROOT / 'blueprints/automation/ups_watch/ups_watch.yaml'
EXAMPLES = ROOT / 'examples/ups_watch'
# Example automations: the UPS of the local app (events) and the UPS of a NAS (status code only).
LOCAL, REMOTE = 0, 1
STATUS = {LOCAL: 'sensor.living_room_ups_status_code', REMOTE: 'sensor.office_ups_status_code'}
MEMORY = {LOCAL: 'input_text.ups_watch_living_room', REMOTE: 'input_text.ups_watch_office'}
APP = 'a0d7b954_nut'
START = datetime(2026, 12, 6, 7, 0, tzinfo=UTC).timestamp()


class UpsEnv:
    async def setup(self, path, example=LOCAL, overrides=None, initial_status='OL', supervisor=True,
                    restart_recovers=False, memory='', memory_max=255, start=START):
        self.path = path
        self.options = dict(example=example, overrides=overrides, supervisor=supervisor,
                            restart_recovers=restart_recovers, memory_max=memory_max)
        self.hass = core.HomeAssistant(str(path))
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config.time_zone = 'Europe/Paris'
        loader.async_setup(self.hass)
        assert await async_load_base_functionality(self.hass)
        self._clock(start)
        assert await async_setup_component(self.hass, 'persistent_notification', {})
        # logger and system_log are always loaded by Home Assistant; no logger configuration.
        assert await async_setup_component(self.hass, 'system_log', {})
        assert await async_setup_component(self.hass, 'logger', {})
        self.memory_entity = MEMORY[example]
        helpers = {e.split('.')[1]: {'min': 0, 'max': memory_max} for e in MEMORY.values()}
        if memory:
            helpers[self.memory_entity.split('.')[1]]['initial'] = memory
        assert await async_setup_component(self.hass, 'input_text', {'input_text': helpers})
        self.example = example
        self.status = STATUS[example]
        self.sent = []
        self.restarts = []
        self.saves = 0
        self.disk = memory
        self.notify_seconds = 0
        self.failing = 'nothing'
        self.restart_recovers = restart_recovers

        async def notify(call):
            if self.failing in call.data['title']:
                raise HomeAssistantError('phone unreachable')
            self.sent.append(dict(call.data))
            if self.notify_seconds:
                await asyncio.sleep(self.notify_seconds)

        async def save(call):
            self.saves += 1
            self.disk = self.memory()

        async def restart(call):
            self.restarts.append(call.data['app'])
            if self.restart_recovers:
                self.state(self.status, 'OL')
        self.hass.services.async_register('script', 'notify_dispatch_global', notify)
        self.hass.services.async_register('hassio', 'app_restart', restart)
        self.hass.services.async_register('homeassistant', 'save_persistent_states', save)
        self._registries(supervisor)
        self.state(self.status, initial_status)
        prefix = self.status.removesuffix('_status_code')
        self.state(f'{prefix}_battery_charge', '100', device_class='battery', unit_of_measurement='%')
        self.state(f'{prefix}_battery_runtime', '5593', device_class='duration', unit_of_measurement='s')
        if example == LOCAL:
            self.state(f'{prefix}_alarms', 'unknown')
        target = path / 'blueprints/automation/fbonelle/ups_watch.yaml'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(BP.read_text())
        config = load_yaml(str(EXAMPLES / 'automations.yaml'))[example]
        # A None value removes the input from the example: the blueprint default applies.
        for key, value in (overrides or {}).items():
            if value is None:
                config['use_blueprint']['input'].pop(key, None)
            else:
                config['use_blueprint']['input'][key] = value
        self.automation = 'automation.' + config['alias'].lower().replace(' — ', '_').replace(' ', '_')
        assert await async_setup_component(self.hass, 'automation', {'automation': [config]})
        await self.hass.async_start()
        await self.drain()
        assert self.hass.data['automation'].get_entity(self.automation)
        assert self.hass.states.get(self.automation).state == 'on'
        return self

    # ------------------------------------------------------------------ clock
    def _clock(self, start):
        """One offset moves the loop timers and the wall clock together."""
        self.wall = start
        self.real_start = self.hass.loop.time()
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
            patch.object(dt_util, 'now', lambda time_zone=None: datetime.fromtimestamp(wall(), time_zone or UTC)),
            patch.object(core, 'time', SimpleNamespace(time=wall)),
            patch.object(entity_helper, 'timer', wall),
            patch.object(event_helper, 'time_tracker_utcnow', lambda: datetime.fromtimestamp(wall(), UTC)),
            patch.object(event_helper, 'time_tracker_timestamp', wall),
        ]
        for p in self.patches:
            p.start()

    async def advance(self, seconds):
        """Let the given number of seconds pass, in steps, so that chained timers all run."""
        step = 1.0
        remaining = float(seconds)
        while remaining > 0:
            self.offset += min(step, remaining)
            remaining -= step
            await self.drain()

    async def drain(self):
        # No async_block_till_done: it would wait for the runs that wait for mains power.
        for _ in range(60):
            await asyncio.sleep(0)

    # ------------------------------------------------------------------ registries and states
    def _entry(self, domain):
        entry = ConfigEntry(domain=domain, entry_id=f'entry_{domain}', title=domain, version=1, minor_version=1,
                            data={}, options={}, source='user', unique_id=f'entry_{domain}', discovery_keys={},
                            subentries_data=None, state=ConfigEntryState.LOADED)
        self.hass.config_entries._entries[entry.entry_id] = entry
        return entry

    def _registries(self, supervisor):
        entities = er.async_get(self.hass)
        devices = dr.async_get(self.hass)
        nut = self._entry('nut')
        for status in STATUS.values():
            prefix = status.removesuffix('_status_code')
            name = prefix.split('.', 1)[1].replace('_', ' ').title()
            device = devices.async_get_or_create(config_entry_id=nut.entry_id, identifiers={('nut', name)},
                                                 name=f'{name} device', manufacturer='Fictional', model='UPS')
            for suffix in ['status_code', 'battery_charge', 'battery_runtime', 'alarms']:
                object_id = f'{prefix.split(".", 1)[1]}_{suffix}'
                created = entities.async_get_or_create('sensor', 'nut', object_id, suggested_object_id=object_id,
                                                       config_entry=nut, device_id=device.id)
                assert created.entity_id == f'sensor.{object_id}'
        if supervisor:
            hassio = self._entry('hassio')
            entities.async_get_or_create('update', 'hassio', 'core', suggested_object_id='home_assistant_core_update',
                                         config_entry=hassio)
            self.hass.states.async_set('update.home_assistant_core_update', 'off')

    def state(self, entity_id, value, **attributes):
        self.hass.states.async_set(entity_id, value, attributes)

    async def set_status(self, value):
        self.state(self.status, value)
        await self.drain()

    async def event(self, notify_type, ups_name='living_room_ups'):
        self.hass.bus.async_fire('nut.ups_event', {'ups_name': ups_name, 'notify_type': notify_type,
                                                    'notify_msg': f'UPS {ups_name} {notify_type}'})
        await self.drain()

    def memory(self):
        """Content of the helper: what survives a restart."""
        return self.hass.states.get(self.memory_entity).state

    async def restart_ha(self, off=30, status=None, power_loss=False):
        """Stop Home Assistant, then start it again after `off` seconds with the same helper. After a
        power loss, the helper has the content of the last save."""
        memory, now = self.disk if power_loss else self.memory(), self.wall + self.offset
        status = status or self.hass.states.get(self.status).state
        await self.close()
        return await UpsEnv().setup(self.path, initial_status=status, memory=memory, start=now + off, **self.options)

    def titles(self):
        return [message['title'] for message in self.sent]

    def notice(self):
        from homeassistant.components.persistent_notification import DOMAIN
        return [n for n in self.hass.data.get(DOMAIN, {}).values()]

    async def close(self):
        await self.hass.async_stop()
        for p in reversed(self.patches):
            p.stop()


async def make(tmp_path, **kwargs):
    return await UpsEnv().setup(tmp_path, **kwargs)


@pytest_asyncio.fixture
async def local(tmp_path):
    env = await make(tmp_path)
    try:
        yield env
    finally:
        await env.close()


@pytest_asyncio.fixture
async def remote(tmp_path):
    env = await make(tmp_path, example=REMOTE)
    try:
        yield env
    finally:
        await env.close()


# ---------------------------------------------------------------------------------- schema

async def test_native_schema_examples_and_defaults(local):
    bp = Blueprint(load_yaml(str(BP)), expected_domain='automation', schema=AUTOMATION_BLUEPRINT_SCHEMA)
    assert bp.name == 'UPS watch — ' + (ROOT / 'src/ups_watch/VERSION').read_text().strip()
    for example in load_yaml(str(EXAMPLES / 'automations.yaml')):
        args = BlueprintInputs(bp, example)
        args.validate()
        PLATFORM_SCHEMA(args.async_substitute())
    minimal = BlueprintInputs(bp, {'use_blueprint': {'path': 'x.yaml', 'input': {
        'status_sensor': STATUS[LOCAL], 'memory': MEMORY[LOCAL]}}})
    minimal.validate()
    defaults = minimal.async_substitute()
    assert defaults['variables']['levels'] == {
        'on_battery': 'critical', 'short_use': 'warning', 'back_on_mains': 'info', 'low_battery': 'critical',
        'replace_battery': 'warning', 'alarm': 'warning', 'unreachable': 'warning', 'reachable_again': 'info'}
    assert defaults['variables']['short_use_delay'] == 10
    assert defaults['variables']['unreachable_delay'] == 300
    assert defaults['variables']['app_slug'] == ''
    # Without the app name, the status code is the source; with it, the app events.
    assert defaults['trigger_variables']['nut_ups_name'] == ''


def test_published_file_has_a_single_notification_step():
    """Every message goes through the same step: the actions chosen by the user appear once."""
    text = BP.read_text()
    assert text.count("!input 'notification_actions'") == 1
    assert '&level_selector' not in text and '*level_selector' not in text


# ---------------------------------------------------------------------------------- app events

async def test_switch_to_battery_then_mains_from_the_app_events(local):
    await local.event('ONBATT')
    await local.advance(5)
    assert local.sent == []
    await local.advance(6)
    assert local.titles() == ['🔋 Living room UPS: on battery']
    assert local.sent[0]['level'] == 'critical'
    assert 'Battery 100 %, estimated runtime 93 min.' in local.sent[0]['message']
    local.state('sensor.living_room_ups_battery_charge', '96', device_class='battery', unit_of_measurement='%')
    await local.advance(109)
    await local.event('ONLINE')
    assert local.titles()[1] == '🔌 Living room UPS: back on mains power'
    assert local.sent[1]['level'] == 'info'
    assert 'after 2 min 00 s on battery. Battery 96 %.' in local.sent[1]['message']


async def test_quick_return_is_a_single_short_use_message(local):
    await local.event('ONBATT')
    await local.advance(3)
    await local.event('ONLINE')
    await local.advance(30)
    assert local.titles() == ['⚡ Living room UPS: short battery use']
    assert local.sent[0]['level'] == 'warning'
    assert 'for 3 s' in local.sent[0]['message']


async def test_events_of_another_ups_are_ignored(local):
    await local.event('ONBATT', ups_name='kitchen_ups')
    await local.advance(20)
    assert local.sent == []


async def test_late_status_code_does_not_contradict_the_app_events(local):
    """The integration reads the UPS once a minute: its status code is late on the app events."""
    await local.event('ONBATT')
    # Mains power for the status code, which has not been read again yet.
    await local.advance(40)
    assert local.titles() == ['🔋 Living room UPS: on battery']
    await local.set_status('OB DISCHRG')
    await local.advance(10)
    await local.event('ONLINE')
    # Still on battery for the status code.
    await local.advance(50)
    await local.set_status('OL CHRG')
    await local.advance(300)
    assert local.titles() == ['🔋 Living room UPS: on battery', '🔌 Living room UPS: back on mains power']


async def test_status_code_replaces_a_lost_app_event(local):
    """The app events are not replayed: one sent while Home Assistant was busy or off is lost."""
    await local.set_status('OB DISCHRG')
    await local.advance(11)
    assert local.titles() == ['🔋 Living room UPS: on battery']
    await local.advance(600)
    await local.set_status('OL CHRG')
    assert local.titles() == ['🔋 Living room UPS: on battery', '🔌 Living room UPS: back on mains power']
    # Power cut between two readings, whose end was lost: the status code never changed.
    await local.advance(300)
    await local.event('ONBATT')
    await local.advance(11)
    assert len(local.sent) == 3
    await local.advance(180)
    assert local.titles()[3] == '🔌 Living room UPS: back on mains power'


async def test_low_battery_from_the_app_event(local):
    await local.event('LOWBATT')
    assert local.titles() == ['🪫 Living room UPS: battery low']
    assert local.sent[0]['level'] == 'critical'


async def test_status_code_returning_to_mains_ends_an_app_switch_to_battery(local):
    """The ONLINE event can be missed (app restart): the status code also ends the wait."""
    await local.event('ONBATT')
    await local.advance(11)
    await local.advance(60)
    await local.set_status('OB DISCHRG')
    await local.advance(60)
    await local.set_status('OL CHRG')
    assert local.titles() == ['🔋 Living room UPS: on battery', '🔌 Living room UPS: back on mains power']


async def test_mains_power_back_while_the_alert_is_being_sent(local):
    """Phone and e-mail take several seconds: a return of mains power meanwhile is not lost."""
    local.notify_seconds = 4
    await local.event('ONBATT')
    await local.advance(12)
    assert local.titles() == ['🔋 Living room UPS: on battery']
    await local.event('ONLINE')
    await local.advance(20)
    assert local.titles() == ['🔋 Living room UPS: on battery', '🔌 Living room UPS: back on mains power']


async def test_low_battery_during_the_short_use_delay_is_not_delayed(local):
    await local.event('ONBATT')
    await local.advance(3)
    await local.event('LOWBATT')
    assert local.titles() == ['🔋 Living room UPS: on battery', '🪫 Living room UPS: battery low']
    # Once per power cut, and not while the battery charges afterwards.
    await local.set_status('OB DISCHRG LB')
    await local.advance(300)
    await local.event('LOWBATT')
    await local.event('ONLINE')
    await local.set_status('OL CHRG LB')
    await local.advance(600)
    assert local.titles()[2:] == ['🔌 Living room UPS: back on mains power']
    await local.event('ONBATT')
    await local.event('LOWBATT')
    assert local.titles()[3:] == ['🔋 Living room UPS: on battery', '🪫 Living room UPS: battery low']


async def test_failing_notification_does_not_hold_back_the_next_one(local):
    local.failing = 'on battery'
    await local.event('ONBATT')
    await local.event('LOWBATT')
    await local.event('ONLINE')
    assert local.titles() == ['🪫 Living room UPS: battery low', '🔌 Living room UPS: back on mains power']


# ---------------------------------------------------------------------------------- status code only

async def test_switch_to_battery_from_the_status_code(remote):
    await remote.set_status('OB DISCHRG')
    await remote.advance(11)
    assert remote.titles() == ['🔋 Office UPS: on battery']
    await remote.set_status('OL CHRG')
    # Charging after a reported switch to battery is not a new event.
    await remote.advance(5)
    assert remote.titles() == ['🔋 Office UPS: on battery', '🔌 Office UPS: back on mains power']


async def test_battery_use_seen_only_through_charging(remote):
    await remote.set_status('OL CHRG')
    assert remote.titles() == ['⚡ Office UPS: short battery use']
    assert 'never seen on battery' in remote.sent[0]['message']
    # The end of the charge and a new charge after a restart of Home Assistant are not events.
    await remote.set_status('OL')
    await remote.set_status('unavailable')
    await remote.set_status('OL CHRG')
    assert len(remote.sent) == 1


async def test_battery_use_seen_only_through_charging_can_be_disabled(tmp_path):
    env = await make(tmp_path, example=REMOTE, overrides={'report_unseen_battery_use': False})
    try:
        await env.set_status('OL CHRG')
        assert env.sent == []
    finally:
        await env.close()


async def test_low_battery_from_the_status_code(remote):
    await remote.set_status('OB DISCHRG LB')
    # The battery is already low: no time to check whether the battery use is short.
    assert remote.titles() == ['🔋 Office UPS: on battery', '🪫 Office UPS: battery low']


async def test_battery_replacement_is_reported_once(remote):
    await remote.set_status('OL RB')
    await remote.set_status('OL CHRG RB')
    await remote.set_status('unavailable')
    await remote.set_status('OL RB')
    assert remote.titles().count('🔧 Office UPS: replace the battery') == 1
    # New battery, then worn out again.
    await remote.set_status('OL')
    await remote.set_status('OL RB')
    assert remote.titles().count('🔧 Office UPS: replace the battery') == 2


async def test_loss_of_contact_during_a_power_cut_does_not_repeat_the_messages(remote):
    await remote.set_status('OB DISCHRG')
    await remote.advance(11)
    await remote.set_status('unavailable')
    await remote.advance(60)
    await remote.set_status('OB DISCHRG')
    await remote.advance(60)
    await remote.set_status('OL CHRG')
    await remote.advance(120)
    assert remote.titles() == ['🔋 Office UPS: on battery', '🔌 Office UPS: back on mains power']
    assert 'after 2 min 11 s on battery' in remote.sent[1]['message']


async def test_new_alarm_is_reported_with_its_text(local):
    local.state('sensor.living_room_ups_alarms', 'Replace battery!')
    await local.advance(60)
    assert local.titles() == ['🔧 Living room UPS: alarm']
    assert local.sent[0]['message'] == 'The UPS reports an alarm: Replace battery!'
    assert local.sent[0]['level'] == 'warning'
    # The same alarm is not repeated; another one that replaces it is a new alarm.
    await local.advance(300)
    local.state('sensor.living_room_ups_alarms', 'unavailable')
    await local.advance(60)
    local.state('sensor.living_room_ups_alarms', 'Replace battery!')
    await local.advance(60)
    assert len(local.sent) == 1
    local.state('sensor.living_room_ups_alarms', 'Overload!')
    await local.advance(60)
    assert local.sent[1]['message'] == 'The UPS reports an alarm: Overload!'
    local.state('sensor.living_room_ups_alarms', 'unknown')
    await local.advance(60)
    local.state('sensor.living_room_ups_alarms', 'Overload!')
    await local.advance(60)
    assert len(local.sent) == 3


# ---------------------------------------------------------------------------------- loss of contact

async def test_app_restart_restores_contact_without_alert(tmp_path):
    env = await make(tmp_path, restart_recovers=True)
    try:
        await env.set_status('unavailable')
        await env.advance(290)
        assert env.restarts == []
        # The contact is checked every minute.
        await env.advance(70)
        assert env.restarts == [APP]
        await env.advance(400)
        assert env.sent == []
    finally:
        await env.close()


async def test_alert_when_the_app_restart_does_not_help(local):
    await local.set_status('unavailable')
    await local.advance(361)
    assert local.restarts == [APP]
    await local.advance(300)
    assert local.titles() == ['❓ Living room UPS: UPS unreachable']
    assert 'restarting the app a0d7b954_nut did not help' in local.sent[0]['message']
    assert local.sent[0]['level'] == 'warning'
    await local.advance(600)
    await local.set_status('OL')
    assert local.titles()[1] == '✅ Living room UPS: UPS reachable again'
    assert 'after 21 min' in local.sent[1]['message']
    # One restart per loss of contact.
    assert local.restarts == [APP]


async def test_alert_without_restart_for_a_remote_server(remote):
    await remote.set_status('unavailable')
    await remote.advance(361)
    assert remote.restarts == []
    assert remote.titles() == ['❓ Office UPS: UPS unreachable']
    # The example silences the return of contact.
    await remote.set_status('OL')
    assert len(remote.sent) == 1


async def test_short_loss_of_contact_is_ignored(local):
    await local.set_status('unavailable')
    await local.advance(120)
    await local.set_status('OL')
    await local.advance(600)
    assert local.sent == [] and local.restarts == []


async def test_ups_already_unreachable_at_start(tmp_path):
    env = await make(tmp_path, initial_status='unavailable')
    try:
        await env.advance(361)
        assert env.restarts == [APP]
        await env.advance(300)
        assert env.titles() == ['❓ Living room UPS: UPS unreachable']
    finally:
        await env.close()


async def test_contact_restored_during_start_is_not_an_event(tmp_path):
    env = await make(tmp_path, initial_status='unavailable')
    try:
        await env.advance(30)
        await env.set_status('OL')
        await env.advance(700)
        assert env.sent == [] and env.restarts == []
    finally:
        await env.close()


# ---------------------------------------------------------------------------------- restarts

@pytest.mark.parametrize('example', [LOCAL, REMOTE])
async def test_power_cut_that_ends_after_a_restart(tmp_path, example):
    env = await make(tmp_path, example=example)
    try:
        await (env.event('ONBATT') if example == LOCAL else env.set_status('OB DISCHRG'))
        await env.set_status('OB DISCHRG')
        await env.advance(130)
        assert len(env.sent) == 1 and env.sent[0]['title'].endswith('on battery')
        env = await env.restart_ha(off=50)
        # The power cut in progress has already been reported.
        await env.advance(300)
        assert env.sent == []
        await env.set_status('OL CHRG')
        await env.advance(120)
        assert len(env.sent) == 1 and env.sent[0]['title'].endswith('back on mains power')
        assert 'after 8 min 00 s on battery' in env.sent[0]['message']
    finally:
        await env.close()


async def test_power_cut_that_ends_while_home_assistant_is_off(tmp_path):
    env = await make(tmp_path)
    try:
        await env.event('ONBATT')
        await env.advance(60)
        env = await env.restart_ha(off=600, status='OL CHRG')
        assert env.titles() == ['🔌 Living room UPS: back on mains power']
    finally:
        await env.close()


async def test_home_assistant_loses_power_during_the_power_cut(tmp_path):
    """The battery of the UPS runs out: Home Assistant stops without writing its helpers."""
    env = await make(tmp_path)
    try:
        await env.event('ONBATT')
        await env.set_status('OB DISCHRG')
        await env.advance(300)
        await env.set_status('OB DISCHRG LB')
        await env.advance(60)
        assert len(env.sent) == 2
        env = await env.restart_ha(off=3600, status='OL CHRG LB', power_loss=True)
        await env.advance(300)
        assert env.titles() == ['🔌 Living room UPS: back on mains power']
        assert 'after 1 h 06 min on battery' in env.sent[0]['message']
    finally:
        await env.close()


@pytest.mark.parametrize('example', [LOCAL, REMOTE])
async def test_start_during_a_power_cut(tmp_path, example):
    env = await make(tmp_path, example=example, initial_status='OB DISCHRG')
    try:
        await env.advance(11)
        assert len(env.sent) == 1 and env.sent[0]['title'].endswith('on battery')
        await env.advance(300)
        await env.set_status('OL')
        assert len(env.sent) == 2 and env.sent[1]['title'].endswith('back on mains power')
    finally:
        await env.close()


@pytest.mark.parametrize(('after', 'title'), [('OB DISCHRG', 'on battery'), ('OL', 'short battery use')])
async def test_restart_during_the_short_use_delay(tmp_path, after, title):
    env = await make(tmp_path, overrides={'short_use_delay': 60})
    try:
        await env.event('ONBATT')
        await env.advance(5)
        assert env.sent == []
        env = await env.restart_ha(off=150, status=after)
        await env.advance(5)
        assert len(env.sent) == 1 and env.sent[0]['title'].endswith(title)
    finally:
        await env.close()


async def test_contact_restored_after_a_restart(tmp_path):
    """Seen on 15 December 2026: « unreachable » at 11:47, restart at 12:14, and no message when the
    UPS came back."""
    env = await make(tmp_path, initial_status='unavailable')
    try:
        await env.advance(661)
        assert env.titles() == ['❓ Living room UPS: UPS unreachable']
        env = await env.restart_ha(off=60)
        # Still unreachable: neither a second alert nor a second restart of the app.
        await env.advance(700)
        assert env.sent == [] and env.restarts == []
        await env.set_status('OL')
        assert env.titles() == ['✅ Living room UPS: UPS reachable again']
        assert 'after 23 min' in env.sent[0]['message']
    finally:
        await env.close()


async def test_restart_reports_neither_known_states_nor_a_charge_in_progress(tmp_path):
    env = await make(tmp_path, example=REMOTE)
    try:
        await env.set_status('OL RB')
        assert env.titles() == ['🔧 Office UPS: replace the battery']
        env = await env.restart_ha(status='OL CHRG RB')
        await env.advance(180)
        assert env.sent == []
    finally:
        await env.close()


async def test_reload_of_the_automation_keeps_the_power_cut(tmp_path):
    env = await make(tmp_path)
    try:
        await env.event('ONBATT')
        await env.advance(11)
        entity = env.hass.data['automation'].get_entity(env.automation)
        await entity.async_turn_off()
        await entity.async_turn_on()
        await env.event('ONLINE')
        assert env.titles()[1] == '🔌 Living room UPS: back on mains power'
    finally:
        await env.close()


async def test_power_state_is_saved_at_once(local):
    """Home Assistant writes the helpers every 15 minutes, and may itself lose power before."""
    await local.advance(300)
    assert local.saves == 0
    await local.event('ONBATT')
    assert local.saves == 1 and local.disk == local.memory()
    await local.set_status('OB DISCHRG')
    await local.advance(300)
    assert local.saves == 2 and local.disk == local.memory()
    await local.event('ONLINE')
    assert local.saves == 3 and local.disk == local.memory() and len(local.memory()) <= 255


async def test_nothing_runs_while_nothing_changes(local):
    before = local.hass.states.get(local.automation).attributes['last_triggered']
    memory = local.memory()
    await local.advance(1800)
    assert local.hass.states.get(local.automation).attributes['last_triggered'] == before
    assert local.memory() == memory and memory.startswith('up1:')


# ---------------------------------------------------------------------------------- settings

@pytest.mark.parametrize('level', ['technical', 'none'])
async def test_level_of_an_event(tmp_path, level):
    env = await make(tmp_path, overrides={'level_low_battery': level})
    try:
        await env.event('LOWBATT')
        if level == 'none':
            assert env.sent == []
        else:
            assert env.sent[0]['level'] == 'technical'
    finally:
        await env.close()


async def test_short_use_delay_zero_reports_at_once(tmp_path):
    env = await make(tmp_path, overrides={'short_use_delay': 0})
    try:
        await env.event('ONBATT')
        assert env.titles() == ['🔋 Living room UPS: on battery']
        await env.event('ONLINE')
        assert env.titles()[1] == '🔌 Living room UPS: back on mains power'
    finally:
        await env.close()


async def test_extra_conditions_hold_notifications_but_not_the_restart(tmp_path):
    env = await make(tmp_path, overrides={'notification_conditions': [{'condition': 'template',
                                                                       'value_template': '{{ false }}'}]})
    try:
        await env.event('LOWBATT')
        await env.set_status('unavailable')
        await env.advance(700)
        assert env.sent == []
        assert env.restarts == [APP]
    finally:
        await env.close()


async def test_default_actions_create_a_persistent_notification(tmp_path):
    env = await make(tmp_path, overrides={'notification_actions': None})
    try:
        await env.event('LOWBATT')
        assert [n['title'] for n in env.notice()] == ['🪫 Living room UPS: battery low']
    finally:
        await env.close()


async def test_name_comes_from_the_device_when_empty(tmp_path):
    env = await make(tmp_path, overrides={'display_name': None})
    try:
        await env.event('LOWBATT')
        assert env.titles() == ['🪫 Living Room Ups device: battery low']
    finally:
        await env.close()


async def test_logging(tmp_path, caplog):
    env = await make(tmp_path, overrides={'logging': True})
    try:
        # INFO is hidden by default: the automation sets the level of its own logger.
        logging.getLogger('ups_watch').setLevel(logging.WARNING)
        await env.event('LOWBATT')
        assert any('low_battery (critical)' in r.message and r.name == 'ups_watch' for r in caplog.records)
    finally:
        await env.close()


# ---------------------------------------------------------------------------------- invalid settings

async def test_missing_status_sensor_is_reported(tmp_path):
    env = await make(tmp_path, overrides={'status_sensor': 'sensor.missing_ups_status_code'})
    try:
        await env.event('LOWBATT')
        notices = env.notice()
        assert [n['title'] for n in notices] == ['UPS watch — configuration']
        assert 'Status code' in notices[0]['message']
        assert env.sent == []
    finally:
        await env.close()


async def test_app_restart_needs_the_supervisor(tmp_path):
    env = await make(tmp_path, supervisor=False)
    try:
        await env.event('LOWBATT')
        assert 'Home Assistant OS or Supervised' in env.notice()[0]['message']
        assert env.sent == []
    finally:
        await env.close()


@pytest.mark.parametrize(('options', 'text'), [
    ({'memory_max': 100}, '255'),
    ({'memory': 'lr1:{"v":1}'}, 'already used'),
    ({'memory': 'up1:{"o":"a00000000","p":"mains"}'}, 'already used'),
    ({'overrides': {'memory': 'input_text.missing'}}, 'Text helper'),
])
async def test_unusable_memory_is_reported(tmp_path, options, text):
    env = await make(tmp_path, **options)
    try:
        await env.advance(301)
        await env.event('LOWBATT')
        [notice] = env.notice()
        assert notice['title'] == 'UPS watch — configuration' and text in notice['message']
        assert env.sent == []
    finally:
        await env.close()


async def test_corrupt_memory_starts_again(tmp_path):
    env = await make(tmp_path, memory='up1:{"o":')
    try:
        assert env.notice() == [] and env.memory().endswith('}')
        await env.event('LOWBATT')
        assert len(env.sent) == 1
    finally:
        await env.close()


async def test_configuration_alert_disappears_once_solved(tmp_path):
    env = await make(tmp_path)
    try:
        await env.drain()
        runtime = 'sensor.living_room_ups_battery_runtime'
        env.hass.states.async_remove(runtime)
        await env.advance(300)
        assert [n['title'] for n in env.notice()] == ['UPS watch — configuration']
        env.state(runtime, '5593', device_class='duration', unit_of_measurement='s')
        await env.advance(60)
        assert env.notice() == []
    finally:
        await env.close()
