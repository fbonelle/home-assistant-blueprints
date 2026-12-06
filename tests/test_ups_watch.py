# SPDX-License-Identifier: GPL-3.0-only
"""Native Home Assistant tests of the UPS watch blueprint.

The UPS sensors are plain states attached to a real NUT config entry and device; the app events
are fired on the real event bus as the Network UPS Tools app fires them. Only the notification
script and the Supervisor restart are recording services. One clock drives the event loop timers
(delays, waits, « for » durations) and the wall clock read by the templates, so that minutes of
UPS life run in milliseconds.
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
from homeassistant.helpers import device_registry as dr, entity as entity_helper, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent
BP = ROOT / 'blueprints/automation/ups_watch/ups_watch.yaml'
EXAMPLES = ROOT / 'examples/ups_watch'
# Example automations: the UPS of the local app (events) and the UPS of a NAS (status code only).
LOCAL, REMOTE = 0, 1
STATUS = {LOCAL: 'sensor.living_room_ups_status_code', REMOTE: 'sensor.office_ups_status_code'}
APP = 'a0d7b954_nut'


class UpsEnv:
    async def setup(self, path, example=LOCAL, overrides=None, initial_status='OL', supervisor=True,
                    restart_recovers=False):
        self.hass = core.HomeAssistant(str(path))
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config.time_zone = 'Europe/Paris'
        loader.async_setup(self.hass)
        assert await async_load_base_functionality(self.hass)
        self._clock(datetime(2026, 12, 6, 7, 0, tzinfo=UTC).timestamp())
        assert await async_setup_component(self.hass, 'persistent_notification', {})
        assert await async_setup_component(self.hass, 'system_log', {})
        self.example = example
        self.status = STATUS[example]
        self.sent = []
        self.restarts = []
        self.restart_recovers = restart_recovers

        async def notify(call):
            self.sent.append(dict(call.data))

        async def restart(call):
            self.restarts.append(call.data['app'])
            if self.restart_recovers:
                self.state(self.status, 'OL')
        self.hass.services.async_register('script', 'notify_dispatch_global', notify)
        self.hass.services.async_register('hassio', 'app_restart', restart)
        self._registries(supervisor)
        self.state(self.status, initial_status)
        prefix = self.status.removesuffix('_status_code')
        self.state(f'{prefix}_battery_charge', '100', device_class='battery', unit_of_measurement='%')
        self.state(f'{prefix}_battery_runtime', '5593', device_class='duration', unit_of_measurement='s')
        if example == LOCAL:
            self.state(f'{prefix}_alarms', 'unknown')
        target = path / 'blueprints/automation/fbonelle/ups_watch.yaml'
        target.parent.mkdir(parents=True)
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
    minimal = BlueprintInputs(bp, {'use_blueprint': {'path': 'x.yaml', 'input': {'status_sensor': STATUS[LOCAL]}}})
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


def test_published_file_spells_out_every_step():
    """The shared steps of the source are copied, not referenced: the editor shows each one."""
    text = BP.read_text()
    assert '&notify' not in text and '*notify' not in text and '*measures' not in text
    # One notification step per message: short use (twice), on battery, back on mains, low battery,
    # battery replacement, alarm, unreachable, reachable again.
    assert text.count("sequence: !input 'notification_actions'") == 9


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


async def test_status_code_is_not_a_trigger_when_the_app_events_are_used(local):
    """The integration reads the UPS once a minute: its status code would repeat the app events."""
    await local.set_status('OB DISCHRG')
    await local.advance(20)
    await local.set_status('OL CHRG')
    await local.advance(20)
    assert local.sent == []


async def test_low_battery_from_the_app_event(local):
    await local.event('LOWBATT')
    assert local.titles() == ['🪫 Living room UPS: battery low']
    assert local.sent[0]['level'] == 'critical'


async def test_status_code_returning_to_mains_ends_an_app_switch_to_battery(local):
    """The ONLINE event can be missed (app restart): the status code also ends the wait."""
    await local.event('ONBATT')
    await local.advance(11)
    await local.set_status('OB DISCHRG')
    await local.set_status('OL CHRG')
    assert local.titles() == ['🔋 Living room UPS: on battery', '🔌 Living room UPS: back on mains power']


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
    assert remote.titles() == ['🪫 Office UPS: battery low']
    await remote.advance(11)
    assert remote.titles() == ['🪫 Office UPS: battery low', '🔋 Office UPS: on battery']


async def test_battery_replacement_is_reported_once(remote):
    await remote.set_status('OL RB')
    await remote.set_status('OL CHRG RB')
    assert remote.titles().count('🔧 Office UPS: replace the battery') == 1


async def test_new_alarm_is_reported_with_its_text(local):
    local.state('sensor.living_room_ups_alarms', 'Replace battery!')
    await local.drain()
    assert local.titles() == ['🔧 Living room UPS: alarm']
    assert local.sent[0]['message'] == 'The UPS reports an alarm: Replace battery!'
    assert local.sent[0]['level'] == 'warning'


# ---------------------------------------------------------------------------------- loss of contact

async def test_app_restart_restores_contact_without_alert(tmp_path):
    env = await make(tmp_path, restart_recovers=True)
    try:
        await env.set_status('unavailable')
        await env.advance(299)
        assert env.restarts == []
        await env.advance(2)
        assert env.restarts == [APP]
        await env.advance(400)
        assert env.sent == []
    finally:
        await env.close()


async def test_alert_when_the_app_restart_does_not_help(local):
    await local.set_status('unavailable')
    await local.advance(301)
    assert local.restarts == [APP]
    await local.advance(300)
    assert local.titles() == ['❓ Living room UPS: UPS unreachable']
    assert 'restarting the app a0d7b954_nut did not help' in local.sent[0]['message']
    assert local.sent[0]['level'] == 'warning'
    await local.advance(600)
    await local.set_status('OL')
    assert local.titles()[1] == '✅ Living room UPS: UPS reachable again'
    assert 'after 20 min' in local.sent[1]['message']
    # One restart per loss of contact.
    assert local.restarts == [APP]


async def test_alert_without_restart_for_a_remote_server(remote):
    await remote.set_status('unavailable')
    await remote.advance(301)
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
        await env.advance(301)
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
        caplog.set_level('INFO', logger='ups_watch')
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
