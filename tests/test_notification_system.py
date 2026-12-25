# SPDX-License-Identifier: GPL-3.0-only
"""Native Home Assistant: the four notification blueprints running together.

Scripts and the relay automation are created from the published blueprints, exactly as in the
example package. Input helpers, persistent notifications, labels and the entity registry are the
real components. Only the outbound services (mobile app, ntfy, SMTP, speech, volume, scenes and
the logbook) are recording doubles; a double can be switched to fail like an unreachable provider.
"""
import asyncio
import hashlib
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio

from homeassistant import core, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.config_entries import ConfigEntries
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity as entity_helper
from homeassistant.helpers import entity_registry as er, issue_registry as ir, label_registry as lr
from homeassistant.helpers.entity_component import EntityComponent
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCES = {
    'script': ['channel_sender.yaml', 'dispatcher.yaml', 'text_to_speech.yaml'],
    'automation': ['mobile_relay.yaml', 'monthly_test.yaml'],
}
PACKAGE = ROOT / 'examples/notification_system/package.yaml'
DISPATCH = 'notify_dispatch_global'
OUTBOUND = {
    'notify': ['mobile_app_my_phone', 'family'],
    'ntfy': ['publish'],
    'smtp': ['send_message'],
    'tts': ['speak'],
    'media_player': ['volume_set', 'play_media'],
    'scene': ['create', 'turn_on'],
    'logbook': ['log'],
}


class NotifyEnv:
    async def setup(self, path, sender=None, dispatcher=None, tts=None, relay=None, monthly=None, before_start=None,
                    memory_max=255):
        # Wednesday 11 November 2026, 10:00 in Paris: daytime, outside the night window.
        self.now = datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
        self.hass = core.HomeAssistant(str(path))
        self.hass.config_entries = ConfigEntries(self.hass, {})
        self.hass.config.time_zone = 'Europe/Paris'
        await self.hass.config.async_set_time_zone('Europe/Paris')
        loader.async_setup(self.hass)
        assert await async_load_base_functionality(self.hass)
        self.patches = [
            patch.object(dt_util, 'now', lambda time_zone=None: self.now.astimezone(time_zone or dt_util.get_default_time_zone())),
            patch.object(dt_util, 'utcnow', lambda: self.now),
            # Imported by name there: date of the last run of an automation.
            patch('homeassistant.helpers.script.utcnow', lambda: self.now),
            patch.object(core, 'time', SimpleNamespace(time=lambda: self.now.timestamp())),
            patch.object(entity_helper, 'timer', lambda: self.now.timestamp()),
        ]
        for p in self.patches:
            p.start()
        # logger and system_log are always loaded by Home Assistant.
        for component in ['persistent_notification', 'system_log', 'logger', 'input_text', 'input_boolean']:
            config = {}
            if component == 'input_text':
                config = {'input_text': {'notify_dedup_slots': {'max': memory_max}}}
            if component == 'input_boolean':
                config = {'input_boolean': {'tts_muted': {}}}
            assert await async_setup_component(self.hass, component, config)
        self.calls = {f'{d}.{s}': [] for d, services in OUTBOUND.items() for s in services}
        self.failing = set()
        for domain, services in OUTBOUND.items():
            for service in services:
                self.hass.services.async_register(domain, service, self._recorder(f'{domain}.{service}'))
        self.hass.states.async_set('zone.home', '1')
        # The ntfy notify entity: 'unknown' until it has sent something, as in Home Assistant.
        self.hass.states.async_set('notify.ntfy_technical', 'unknown')
        self._speakers()
        for domain, files in SOURCES.items():
            target = path / 'blueprints' / domain / 'fbonelle/notification_system'
            target.mkdir(parents=True, exist_ok=True)
            for name in files:
                (target / name).write_text((ROOT / 'blueprints' / domain / 'notification_system' / name).read_text())
        package = load_yaml(str(PACKAGE))
        scripts = package['script']
        scripts['notify_send_channel']['use_blueprint']['input'].update(sender or {})
        scripts[DISPATCH]['use_blueprint']['input'].update(dispatcher or {})
        scripts['tts_engine']['use_blueprint']['input'].update(tts or {})
        automations = package['automation']
        automations[0]['use_blueprint']['input'].update(relay or {})
        automations[1]['use_blueprint']['input'].update(monthly or {})
        self.package = package
        assert await async_setup_component(self.hass, 'script', {'script': scripts})
        if before_start:
            await before_start(self)
        assert await async_setup_component(self.hass, 'automation', {'automation': automations})
        await self.hass.async_start()
        await self.drain()
        for name in ['notify_send_channel', DISPATCH, 'tts_engine']:
            assert self.hass.states.get(f'script.{name}') is not None, name
        for name in ['mobile_relay', 'monthly_test']:
            assert self.hass.states.get(f'automation.notifications_{name}') is not None, name
        return self

    def _recorder(self, name):
        async def record(call):
            self.calls[name].append(dict(call.data))
            if name in self.failing:
                raise HomeAssistantError(f'{name} unreachable')
        return record

    def _speakers(self):
        entities = er.async_get(self.hass)
        labels = lr.async_get(self.hass)
        label = labels.async_create('tts')
        self.label_id = label.label_id
        for obj, state in [('salon', 'idle'), ('cuisine', 'playing'), ('bureau', 'unavailable'), ('garage', 'idle')]:
            entry = entities.async_get_or_create('media_player', 'test', obj, suggested_object_id=obj)
            if obj != 'garage':
                entities.async_update_entity(entry.entity_id, labels={label.label_id})
            self.hass.states.async_set(entry.entity_id, state)

    async def drain(self):
        for _ in range(40):
            await asyncio.sleep(0)
        await self.hass.async_block_till_done()

    async def notify(self, advance=0, **data):
        self.now += timedelta(seconds=advance)
        await self.hass.services.async_call('script', DISPATCH, data, blocking=True)
        await self.drain()

    def notifications(self):
        from homeassistant.components.persistent_notification import DOMAIN
        return {n['notification_id']: n for n in self.hass.data.get(DOMAIN, {}).values()}

    def logs(self):
        from homeassistant.components.system_log import DOMAIN
        handler = self.hass.data[DOMAIN]
        return [' '.join(e.to_dict()['message']) for e in handler.records.values()]

    def sent(self, name):
        return self.calls[name]

    async def close(self):
        await self.hass.async_stop()
        for p in reversed(self.patches):
            p.stop()


@pytest_asyncio.fixture
async def env(tmp_path):
    e = await NotifyEnv().setup(tmp_path)
    try:
        yield e
    finally:
        await e.close()


async def make(tmp_path, **kw):
    return await NotifyEnv().setup(tmp_path, **kw)


async def test_blueprints_are_valid_and_versioned():
    version = (ROOT / 'src/notification_system/VERSION').read_text().strip()
    for domain, files in SOURCES.items():
        for name in files:
            data = load_yaml(str(ROOT / 'blueprints' / domain / 'notification_system' / name))
            bp = Blueprint(data, expected_domain=domain,
                           schema=AUTOMATION_BLUEPRINT_SCHEMA if domain == 'automation' else BLUEPRINT_SCHEMA)
            assert bp.name.endswith('— ' + version)
            assert bp.metadata['source_url'].endswith(f'/blueprints/{domain}/notification_system/{name}')
    relay = Blueprint(load_yaml(str(ROOT / 'blueprints/automation/notification_system/mobile_relay.yaml')),
                      expected_domain='automation', schema=AUTOMATION_BLUEPRINT_SCHEMA)
    minimal = BlueprintInputs(relay, {'use_blueprint': {'path': 'x.yaml', 'input': {'dispatcher_script': 'script.x'}}})
    minimal.validate()
    defaults = minimal.async_substitute()['variables']
    assert defaults['critical_markers'] == ['🚨', 'Emergency', 'Failure']
    assert defaults['dismissed_prefixes'] == [] and defaults['target'] == 'main'


async def test_info_goes_to_mobile_only_with_a_trace(env):
    await env.notify(title='Washing machine', message='The cycle is finished.')
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['title'] == 'Washing machine' and push['message'] == 'The cycle is finished.'
    data = push['data']
    assert data['group'] == 'ha_info' and data['color'] == '#2196F3' and data['subtitle'] == 'ℹ️ INFO'
    assert data['push'] == {'sound': {'name': 'default'}} and 'priority' not in data
    assert data['url'] == data['clickAction'] == '/lovelace/0'
    assert data['tag'].startswith('sys_disp_') and data['tag'] in env.notifications()
    for name in ['notify.family', 'ntfy.publish', 'smtp.send_message', 'tts.speak', 'logbook.log']:
        assert env.sent(name) == [], name


async def test_night_is_silent_and_target_all_uses_family(env):
    env.now = datetime(2026, 11, 11, 21, 30, tzinfo=UTC)  # 22:30 in Paris
    await env.notify(title='Door', message='Open', target='all')
    assert env.sent('notify.mobile_app_my_phone') == []
    [push] = env.sent('notify.family')
    # The iOS app and its push server only recognise the bare text « none »: inside a mapping it
    # would be the name of a missing sound file, for which iOS plays its default sound.
    assert push['data']['push'] == {'sound': 'none'}


async def test_family_falls_back_to_main_phone_when_not_configured(tmp_path):
    e = await make(tmp_path, sender={'family_service': ''})
    try:
        await e.notify(title='Mail', message='Arrived', target='all')
        assert len(e.sent('notify.mobile_app_my_phone')) == 1 and e.sent('notify.family') == []
    finally:
        await e.close()


async def test_critical_pierces_silence_emails_and_speaks(env):
    entries = []
    env.hass.bus.async_listen('logbook_entry', lambda event: entries.append(event.data))
    env.now = datetime(2026, 11, 11, 23, 0, tzinfo=UTC)  # midnight: critical still speaks
    await env.notify(title='Leak', message="Water detected in the cellar", level='critical',
                     entity_id='binary_sensor.fuite_cave')
    [push] = env.sent('notify.mobile_app_my_phone')
    data = push['data']
    assert data['push'] == {'sound': {'name': 'default', 'critical': 1, 'volume': 1.0}}
    assert data['priority'] == 'high' and data['ttl'] == 0 and data['channel'] == 'Critical alert'
    assert data['url'] == '/history?entity_id=binary_sensor.fuite_cave' and data['color'] == '#D32F2F'
    [mail] = env.sent('smtp.send_message')
    assert mail['entity_id'] == ['notify.smtp_alerts'] and mail['title'] == '🚨 ALERT: Leak'
    assert 'href="https://ha.example.org/history?entity_id=binary_sensor.fuite_cave"' in mail['html']
    assert 'attachments' not in mail
    [log] = entries
    assert log['name'] == 'Notification CRITICAL' and log['entity_id'] == f'script.{DISPATCH}'
    speakers = sorted(c['media_player_entity_id'] for c in env.sent('tts.speak'))
    assert speakers == ['media_player.cuisine', 'media_player.salon']
    assert env.sent('tts.speak')[0]['message'] == 'Leak. Water detected in the cellar'
    assert env.sent('media_player.volume_set') == [] and env.sent('scene.create') == []


async def test_levels_that_ring_at_night_are_configurable(tmp_path):
    e = await make(tmp_path, dispatcher={'night_sound_levels': ['critical', 'warning']})
    try:
        e.now = datetime(2026, 11, 11, 23, 0, tzinfo=UTC)
        for level in ['info', 'warning', 'critical']:
            await e.notify(title='Night', message=level, level=level)
        sounds = [c['data']['push']['sound'] for c in e.sent('notify.mobile_app_my_phone')]
        assert sounds == ['none', {'name': 'default'}, {'name': 'default', 'critical': 1, 'volume': 1.0}]
    finally:
        await e.close()


async def test_critical_always_rings_even_when_called_silent(env):
    await env.hass.services.async_call('script', 'notify_send_channel', {
        'channel': 'mobile', 'title': 'Leak', 'message': 'Cellar', 'is_critical': True, 'sound_name': 'none'},
        blocking=True)
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['data']['push'] == {'sound': {'name': 'default', 'critical': 1, 'volume': 1.0}}


async def test_ntfy_fallback_follows_the_night_rule(env):
    env.failing.add('ntfy.publish')
    await env.notify(title='Backup', message='Failed by day', level='technical')
    env.now = datetime(2026, 11, 11, 23, 0, tzinfo=UTC)
    await env.notify(title='Backup', message='Failed at night', level='technical')
    sounds = [c['data']['push']['sound'] for c in env.sent('notify.mobile_app_my_phone')]
    assert sounds == [{'name': 'default'}, 'none']


async def test_warning_speaks_by_day_only_when_someone_is_home(env):
    await env.notify(title='Window', message='Open in the rain', level='warning')
    assert len(env.sent('tts.speak')) == 2 and env.sent('media_player.volume_set') == []
    env.hass.states.async_set('zone.home', '0')
    await env.notify(title='Window', message='Still open', level='warning')
    assert len(env.sent('tts.speak')) == 2
    env.hass.states.async_set('zone.home', '2')
    env.now = datetime(2026, 11, 11, 21, 0, tzinfo=UTC)
    await env.notify(title='Window', message='Open at night', level='warning')
    assert len(env.sent('tts.speak')) == 2
    await env.notify(title='Info', message='Forced', tts=True)
    assert len(env.sent('tts.speak')) == 4


async def test_technical_goes_to_ntfy_with_app_link(env):
    await env.notify(title='🔧 Zigbee', message='Coordinator restarted', level='technical',
                     data={'snapshot_file': '/config/www/snapshots/cam.jpg'})
    [publish] = env.sent('ntfy.publish')
    assert publish['entity_id'] == 'notify.ntfy_technical' and publish['tags'] == ['hammer_and_wrench', 'server']
    assert publish['click'] == 'homeassistant://navigate/config/logs' and publish['priority'] == 3
    assert publish['attach'] == 'https://ha.example.org/local/snapshots/cam.jpg'
    assert publish['icon'] == 'https://ha.example.org/static/icons/favicon-192x192.png'
    assert env.sent('notify.mobile_app_my_phone') == [] and env.sent('tts.speak') == []


async def test_ntfy_failure_falls_back_to_mobile(env):
    env.failing.add('ntfy.publish')
    await env.notify(title='Backup', message='Failed', level='technical')
    assert len(env.sent('ntfy.publish')) == 1
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['title'] == '🚨 FALLBACK NTFY: Backup' and push['data']['subtitle'] == '🔧 SYSTEM'
    assert any('ntfy failed' in line for line in env.logs())


@pytest.mark.parametrize('state', ['unavailable', None])
async def test_unavailable_ntfy_entity_falls_back_instead_of_losing_the_message(env, state):
    """Home Assistant drops a send to an unavailable entity with a mere warning.

    Unavailable for longer than the wait, or absent: the fallback is immediate."""
    if state is None:
        env.hass.states.async_remove('notify.ntfy_technical')
    else:
        env.hass.states.async_set('notify.ntfy_technical', state)
    loop = asyncio.get_running_loop()
    started = loop.time()
    await env.notify(advance=121, title='Backup', message='Failed', level='technical')
    assert loop.time() - started < 2
    assert env.sent('ntfy.publish') == []
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['title'] == '🚨 FALLBACK NTFY: Backup'
    assert any('ntfy failed' in line for line in env.logs())


async def test_ntfy_just_unavailable_at_start_up_is_awaited(env):
    """Seen on 16 November 2026: ntfy comes back about 45 s after Home Assistant starts, while the
    first notifications (Zigbee2MQTT back up) are already being sent."""
    env.hass.states.async_set('notify.ntfy_technical', 'unavailable')
    env.now += timedelta(seconds=30)
    task = asyncio.create_task(env.hass.services.async_call(
        'script', DISPATCH, {'title': '🟢 Zigbee2MQTT Up', 'message': 'Bridge back', 'level': 'technical'},
        blocking=True))
    # async_block_till_done would wait for the pending wait itself: let the loop run instead.
    await asyncio.sleep(1)
    assert not task.done() and env.sent('ntfy.publish') == []
    env.hass.states.async_set('notify.ntfy_technical', 'unknown')
    await asyncio.wait_for(task, 5)
    await env.drain()
    [publish] = env.sent('ntfy.publish')
    assert publish['title'] == '🟢 Zigbee2MQTT Up'
    assert env.sent('notify.mobile_app_my_phone') == []
    assert not any('ntfy failed' in line for line in env.logs())


async def test_ntfy_that_does_not_come_back_falls_back_after_the_wait(tmp_path):
    e = await make(tmp_path, sender={'ntfy_wait': 2})
    try:
        e.hass.states.async_set('notify.ntfy_technical', 'unavailable')
        loop = asyncio.get_running_loop()
        started = loop.time()
        await e.notify(title='Backup', message='Failed', level='technical')
        assert 1.5 < loop.time() - started < 5
        assert e.sent('ntfy.publish') == []
        [push] = e.sent('notify.mobile_app_my_phone')
        assert push['title'] == '🚨 FALLBACK NTFY: Backup'
    finally:
        await e.close()


async def test_ntfy_wait_zero_never_waits(tmp_path):
    e = await make(tmp_path, sender={'ntfy_wait': 0})
    try:
        e.hass.states.async_set('notify.ntfy_technical', 'unavailable')
        loop = asyncio.get_running_loop()
        started = loop.time()
        await e.notify(title='Backup', message='Failed', level='technical')
        assert loop.time() - started < 2
        assert len(e.sent('notify.mobile_app_my_phone')) == 1
    finally:
        await e.close()


async def test_no_fallback_when_disabled(tmp_path):
    e = await make(tmp_path, dispatcher={'ntfy_fallback': False})
    try:
        e.failing.add('ntfy.publish')
        await e.notify(title='Backup', message='Failed', level='technical')
        assert e.sent('notify.mobile_app_my_phone') == []
    finally:
        await e.close()


async def test_email_failure_is_logged_and_mobile_still_sent(env):
    env.failing.add('smtp.send_message')
    await env.notify(title='Fire', message='Smoke', level='critical')
    assert len(env.sent('smtp.send_message')) == 1 and len(env.sent('notify.mobile_app_my_phone')) == 1
    # Extra copy, sent in the background: Home Assistant itself logs the failure of the sender script.
    assert any('smtp.send_message unreachable' in line for line in env.logs())


async def test_failure_of_the_only_channel_is_logged_and_can_be_retried(tmp_path):
    e = await make(tmp_path, dispatcher={'mobile_levels': ['info'], 'email_levels': ['warning']})
    try:
        e.failing.add('smtp.send_message')
        await e.notify(title='Boiler', message='Off', level='warning')
        assert any('E-mail failed' in line for line in e.logs())
        e.failing.clear()
        await e.notify(advance=1, title='Boiler', message='Off', level='warning')
        await e.notify(advance=1, title='Boiler', message='Off', level='warning')
        assert len(e.sent('smtp.send_message')) == 2  # one failure, one success, then a duplicate
    finally:
        await e.close()


async def test_extra_copies_never_hold_back_the_caller(tmp_path):
    """An SMTP server that does not answer and an ntfy entity awaited at start-up must not delay a
    critical caller, for example a fire alarm that opens the shutters after the notification."""
    e = await make(tmp_path, dispatcher={'ntfy_levels': ['technical', 'critical']})
    release = asyncio.Event()

    async def hanging(call):
        await release.wait()
        e.calls['smtp.send_message'].append(dict(call.data))
    try:
        e.hass.services.async_register('smtp', 'send_message', hanging)
        e.hass.states.async_set('notify.ntfy_technical', 'unavailable')
        await asyncio.wait_for(e.hass.services.async_call('script', DISPATCH, {
            'title': 'Fire', 'message': 'Smoke', 'level': 'critical'}, blocking=True), 2)
        assert len(e.sent('notify.mobile_app_my_phone')) == 1
        assert e.sent('smtp.send_message') == [] and e.sent('ntfy.publish') == []
        # Both leave as soon as their provider answers.
        e.hass.states.async_set('notify.ntfy_technical', 'unknown')
        release.set()
        await e.drain()
        assert len(e.sent('smtp.send_message')) == 1 and len(e.sent('ntfy.publish')) == 1
        # No fallback: the phone already has the message.
        assert len(e.sent('notify.mobile_app_my_phone')) == 1
    finally:
        release.set()
        await e.close()


async def test_critical_uses_its_own_ntfy_topic_at_the_highest_priority(tmp_path):
    e = await make(tmp_path, dispatcher={'ntfy_levels': ['technical', 'critical']},
                   sender={'ntfy_critical_entity': 'notify.ntfy_urgent'})
    try:
        e.hass.states.async_set('notify.ntfy_urgent', 'unknown')
        await e.notify(title='Leak', message='Cellar: \'water\' & "mud"\nSecond line', level='critical')
        await e.notify(title='Backup', message='Done', level='technical')
        urgent, technical = e.sent('ntfy.publish')
        assert (urgent['entity_id'], urgent['priority'], urgent['tags']) == ('notify.ntfy_urgent', 5, ['rotating_light'])
        assert urgent['message'] == 'Cellar: \'water\' & "mud"\nSecond line'
        assert (technical['entity_id'], technical['priority']) == ('notify.ntfy_technical', 3)
        assert technical['tags'] == ['hammer_and_wrench', 'server']
        # The call still decides when it gives its own values.
        await e.notify(title='Leak', message='Again', level='critical', data={'priority': 4, 'tags': ['droplet']})
        assert (e.sent('ntfy.publish')[-1]['priority'], e.sent('ntfy.publish')[-1]['tags']) == (4, ['droplet'])
    finally:
        await e.close()


async def test_critical_ntfy_failure_does_not_repeat_the_message_on_the_phone(tmp_path):
    e = await make(tmp_path, dispatcher={'ntfy_levels': ['technical', 'critical']})
    try:
        e.failing.add('ntfy.publish')
        await e.notify(title='Leak', message='Cellar', level='critical')
        assert [c['title'] for c in e.sent('notify.mobile_app_my_phone')] == ['Leak']
        assert any('ntfy.publish unreachable' in line for line in e.logs())
    finally:
        await e.close()


@pytest.mark.parametrize('level', ['error', 'Criticall'])
async def test_unknown_level_is_a_warning_and_is_reported(env, level):
    await env.notify(title='GitOps', message='Agent unreachable', level=level)
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['data']['group'] == 'ha_warning'
    assert any(f'Unknown level « {level.lower()} »' in line for line in env.logs())


@pytest.mark.parametrize('level', [None, '', 'info', ' Info '])
async def test_missing_or_known_level_reports_nothing(env, level):
    await env.notify(title='Door', message='Open', **({} if level is None else {'level': level}))
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['data']['group'] == 'ha_info' and not any('Unknown level' in line for line in env.logs())


async def test_email_texts_are_escaped(tmp_path):
    e = await make(tmp_path, sender={'email_heading': 'Home <alert>', 'email_button': 'Open & see'})
    try:
        await e.notify(title='CO2 > 1000 & rising', message='Sensor <kitchen>\nOpen "the" window',
                       level='critical', data={'click': 'https://x.example.org/?a=1&b="2"', 'html': '<ul><li>1</li></ul>'})
        [mail] = e.sent('smtp.send_message')
        assert 'CO2 &gt; 1000 &amp; rising</h3>' in mail['html']
        assert 'Sensor &lt;kitchen&gt;<br>Open &#34;the&#34; window' in mail['html']
        assert 'Home &lt;alert&gt;</h2>' in mail['html'] and '>Open &amp; see</a>' in mail['html']
        assert 'href="https://x.example.org/?a=1&amp;b=&#34;2&#34;"' in mail['html']
        # HTML on purpose, and plain text parts: left as they are.
        assert '<ul><li>1</li></ul>' in mail['html']
        assert mail['title'] == '🚨 ALERT: CO2 > 1000 & rising' and mail['message'] == 'Sensor <kitchen>\nOpen "the" window'
    finally:
        await e.close()


async def test_ntfy_without_link_or_icon(env):
    """ntfy refuses an empty link: the keys without a value are left out."""
    await env.hass.services.async_call('script', 'notify_send_channel', {'channel': 'ntfy', 'title': 'A', 'message': 'B'},
                                       blocking=True, return_response=True)
    [push] = env.sent('ntfy.publish')
    assert push == {'entity_id': 'notify.ntfy_technical', 'title': 'A', 'message': 'B', 'priority': 3, 'tags': [],
                    'markdown': True}


async def test_texts_of_the_phone_are_configurable(tmp_path):
    e = await make(tmp_path, dispatcher={'critical_subtitle': '🚨 URGENCE', 'technical_subtitle': '🔧 SYSTÈME',
                                         'fallback_prefix': 'Secours ntfy :'}, relay={'default_title': 'Message'})
    try:
        await e.notify(title='Leak', message='Cellar', level='critical')
        await e.notify(title='Boiler', message='Hot', level='warning')
        e.failing.add('ntfy.publish')
        await e.notify(title='Backup', message='Done', level='technical')
        await e.hass.services.async_call('persistent_notification', 'create', {'message': 'x', 'notification_id': 'n'}, blocking=True)
        await e.drain()
        found = [(c['title'], c['data']['subtitle']) for c in e.sent('notify.mobile_app_my_phone')]
        assert found == [('Leak', '🚨 URGENCE'), ('Boiler', '⚠️ WARNING'), ('Secours ntfy : Backup', '🔧 SYSTÈME'),
                         ('Message', 'ℹ️ INFO')]
    finally:
        await e.close()


async def test_email_attachment_forms(env):
    await env.notify(title='Doorbell', message='Visitor', level='critical',
                     data={'snapshot_file': '/local/snapshots/porte.jpg', 'click': '/lovelace/camera'})
    [mail] = env.sent('smtp.send_message')
    assert mail['attachments'] == [{'media_source': {
        'media_content_id': 'media-source://media_source/local/snapshots/porte.jpg',
        'media_content_type': 'image/jpeg'}, 'filename': 'porte.jpg', 'content_id': 'snapshot'}]
    assert 'cid:snapshot' in mail['html'] and 'https://ha.example.org/lovelace/camera' in mail['html']
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['data']['image'] == 'https://ha.example.org/local/snapshots/porte.jpg'
    await env.notify(title='Doorbell', message='Remote visitor', level='critical',
                     data={'snapshot_file': 'https://cam.example.org/a.png?x=1'})
    mail = env.sent('smtp.send_message')[-1]
    assert 'attachments' not in mail and 'src="https://cam.example.org/a.png?x=1"' in mail['html']


async def test_duplicates_are_dropped_inside_the_window(env, caplog):
    caplog.set_level(logging.INFO, logger='notification_system')
    await env.notify(title='Door', message='Open')
    await env.notify(advance=60, title='Door', message='Open')
    await env.notify(advance=60, title='Garage', message='Open')
    await env.notify(advance=60, title='Door', message='Open')
    assert [c['title'] for c in env.sent('notify.mobile_app_my_phone')] == ['Door', 'Garage']
    # Same text, higher level: an escalation is not a duplicate.
    await env.notify(title='Door', message='Open', level='warning')
    assert len(env.sent('notify.mobile_app_my_phone')) == 3
    # The window is fixed: 300 s after the first send, the message passes again.
    await env.notify(advance=200, title='Door', message='Open')
    assert len(env.sent('notify.mobile_app_my_phone')) == 4
    # A dropped duplicate is normal operation: logged at INFO, never as a warning.
    assert not any('Duplicate dropped' in line for line in env.logs())
    assert any(r.name == 'notification_system' and r.levelno == logging.INFO and 'Duplicate dropped' in r.getMessage()
               for r in caplog.records)
    assert logging.getLogger('notification_system').level == logging.INFO
    assert len(env.hass.states.get('input_text.notify_dedup_slots').state) <= 255


async def test_fingerprint_made_only_of_digits_is_still_a_duplicate(env):
    """Home Assistant turns a rendered text made only of digits into a number."""
    message = next(m for m in (f'Message {i}' for i in range(10000))
                   if (h := hashlib.md5(f'info::Door::{m}'.encode()).hexdigest()[:10]).isdigit() and h[0] != '0')
    await env.notify(title='Door', message=message)
    await env.notify(advance=60, title='Door', message=message)
    assert len(env.sent('notify.mobile_app_my_phone')) == 1


async def test_memory_fits_a_helper_shorter_than_recommended(tmp_path):
    """A value longer than the helper would be refused: nothing would be remembered any more."""
    e = await make(tmp_path, memory_max=50)
    try:
        for i in range(4):
            await e.notify(advance=1, title='Door', message=f'Open {i}')
        await e.notify(advance=1, title='Door', message='Open 3')
        assert len(e.sent('notify.mobile_app_my_phone')) == 4
        assert 21 <= len(e.hass.states.get('input_text.notify_dedup_slots').state) <= 50
    finally:
        await e.close()


async def test_corrupt_memory_never_suppresses(env):
    await env.hass.services.async_call('input_text', 'set_value', {
        'entity_id': 'input_text.notify_dedup_slots', 'value': 'garbage|12:|:abc|x:y'}, blocking=True)
    await env.notify(title='Test', message='Passes')
    assert len(env.sent('notify.mobile_app_my_phone')) == 1


async def test_caller_notification_id_is_prefixed_once(env):
    await env.notify(title='A', message='1', data={'notif_id': 'lave_linge'})
    await env.notify(title='B', message='2', data={'notif_id': 'sys_disp_seche_linge'})
    tags = [c['data']['tag'] for c in env.sent('notify.mobile_app_my_phone')]
    assert tags == ['sys_disp_lave_linge', 'sys_disp_seche_linge']
    assert {'sys_disp_lave_linge', 'sys_disp_seche_linge'} <= set(env.notifications())


async def test_tts_mute_and_missing_speakers(tmp_path):
    e = await make(tmp_path)
    try:
        await e.hass.services.async_call('input_boolean', 'turn_on', {'entity_id': 'input_boolean.tts_muted'},
                                         blocking=True)
        await e.notify(title='Window', message='Open', level='warning')
        await e.notify(title='Info', message='Forced', tts=True)
        assert e.sent('tts.speak') == []
        # The mute switch never silences a critical message, unless configured so.
        await e.notify(title='Leak', message='Cellar', level='critical')
        assert len(e.sent('tts.speak')) == 2
    finally:
        await e.close()
    e = await make(tmp_path / 'a', tts={'unmuted_levels': []})
    try:
        await e.hass.services.async_call('input_boolean', 'turn_on', {'entity_id': 'input_boolean.tts_muted'},
                                         blocking=True)
        await e.notify(title='Leak', message='Cellar', level='critical')
        assert e.sent('tts.speak') == []
    finally:
        await e.close()
    e = await make(tmp_path / 'b', tts={'speaker_label': 'absent'})
    try:
        await e.notify(title='Leak', message='Cellar', level='critical')
        await e.drain()
        assert e.sent('tts.speak') == [] and e.sent('scene.create') == []
        assert any('No speaker available' in line for line in e.logs())
    finally:
        await e.close()


async def create(env, notification_id, title, message='Detail'):
    await env.hass.services.async_call('persistent_notification', 'create', {
        'notification_id': notification_id, 'title': title, 'message': message}, blocking=True)
    await env.drain()


async def dismiss(env, notification_id):
    await env.hass.services.async_call('persistent_notification', 'dismiss',
                                       {'notification_id': notification_id}, blocking=True)
    await env.drain()


async def test_relay_levels_and_one_to_one_dismiss(env):
    await create(env, 'zha_reset', '⚠️ Zigbee alert')
    [push] = env.sent('notify.mobile_app_my_phone')
    assert push['title'] == '⚠️ Zigbee alert' and push['data']['tag'] == 'sys_disp_zha_reset'
    assert push['data']['group'] == 'ha_warning'
    # skip_trace: the relayed notification is not duplicated as sys_disp_zha_reset.
    assert set(env.notifications()) == {'zha_reset'}
    await dismiss(env, 'zha_reset')
    assert env.sent('notify.mobile_app_my_phone')[-1] == {
        'message': 'clear_notification', 'data': {'tag': 'sys_disp_zha_reset'}}
    for nid, title, level in [('a', '🚨 Boiler failure', 'critical'), ('b', '📡 Network', 'technical'),
                              ('c', 'Update available', 'info')]:
        await create(env, nid, title)
    groups = [c['data'].get('group') for c in env.sent('notify.mobile_app_my_phone')[-2:]]
    assert groups == ['ha_critical', 'ha_info']
    assert [p['title'] for p in env.sent('ntfy.publish')] == ['📡 Network']


def pushes(env):
    """Messages received by the phone, without the orders to clear a notification."""
    return [c['message'] for c in env.sent('notify.mobile_app_my_phone') if c['message'] != 'clear_notification']


async def test_notification_rewritten_with_the_same_text_is_sent_once(env):
    """A check that runs every 5 minutes writes its unchanged configuration alert again each time."""
    for _ in range(24):
        await create(env, 'watchdog_configuration', 'Integration watchdog unavailable', 'Wrong setting')
        env.now += timedelta(seconds=301)
    assert pushes(env) == ['Wrong setting']
    # Still on screen after a day: one reminder.
    env.now += timedelta(hours=23)
    await create(env, 'watchdog_configuration', 'Integration watchdog unavailable', 'Wrong setting')
    assert pushes(env) == ['Wrong setting', 'Wrong setting']


async def test_notification_rewritten_with_another_text_is_sent_at_once(env):
    for text in ['1 update', '2 updates', '1 update']:
        await create(env, 'updates', 'Updates', text)
        env.now += timedelta(seconds=301)
    # The phone shows the text of the notification, even when it goes back to an earlier one.
    assert pushes(env) == ['1 update', '2 updates', '1 update']
    # Quick alternation stays limited to one message of each text per window.
    for i in range(10):
        await create(env, 'updates', 'Updates', ['3 updates', '4 updates'][i % 2])
        env.now += timedelta(seconds=10)
    assert pushes(env)[3:] == ['3 updates', '4 updates']


async def test_notification_dismissed_then_created_again_is_sent_again(env):
    await create(env, 'boiler', 'Boiler', 'Pressure low')
    env.now += timedelta(seconds=301)
    await dismiss(env, 'boiler')
    await create(env, 'boiler', 'Boiler', 'Pressure low')
    assert pushes(env) == ['Pressure low', 'Pressure low']


async def test_two_notifications_with_the_same_text_do_not_wake_each_other(env):
    for _ in range(12):
        await create(env, 'watchdog_a', 'Integration watchdog unavailable', 'Wrong setting')
        await create(env, 'watchdog_b', 'Integration watchdog unavailable', 'Wrong setting')
        env.now += timedelta(seconds=301)
    assert pushes(env) == ['Wrong setting', 'Wrong setting']


async def test_messages_of_other_automations_do_not_reset_a_rewritten_notification(env):
    for i in range(12):
        await create(env, 'watchdog_configuration', 'Integration watchdog unavailable', 'Wrong setting')
        await env.notify(advance=301, title='Washing machine', message=f'Cycle {i}')
    assert pushes(env).count('Wrong setting') == 1
    assert len(env.hass.states.get('input_text.notify_dedup_slots').state) <= 255


async def test_relay_never_loops_on_its_own_notifications(env):
    await env.notify(title='Washing machine', message='Finished')
    assert len(env.sent('notify.mobile_app_my_phone')) == 1
    await env.drain()
    assert len(env.sent('notify.mobile_app_my_phone')) == 1


async def test_relay_ignored_and_dismissed_prefixes(tmp_path):
    e = await make(tmp_path, relay={'ignored_prefixes': ['silent_'],
                                    'dismissed_prefixes': ['capfile_energy_manual_']})
    try:
        await create(e, 'silent_1', '⚠️ Muted alert')
        assert e.sent('notify.mobile_app_my_phone') == [] and 'silent_1' in e.notifications()
        # Never sent, so nothing to clear on the phone.
        await dismiss(e, 'silent_1')
        assert e.sent('notify.mobile_app_my_phone') == []
        await create(e, 'capfile_energy_manual_01ABC', 'Capfile — Set up the Energy dashboard')
        assert 'capfile_energy_manual_01ABC' not in e.notifications()
        # Never sent, so nothing to clear on the phone either.
        assert e.sent('notify.mobile_app_my_phone') == []
    finally:
        await e.close()


async def test_relay_never_replays_notifications_present_at_startup(tmp_path):
    async def before(e):
        await create(e, 'other_old', '⚠️ Old alert')
    e = await make(tmp_path, before_start=before)
    try:
        assert 'other_old' in e.notifications() and e.sent('notify.mobile_app_my_phone') == []
    finally:
        await e.close()


@pytest.mark.parametrize('title', ['Login attempt failed', 'Banning IP address'])
async def test_refused_sign_in_is_a_warning(env, title):
    await create(env, 'http-login', title)
    assert env.sent('notify.mobile_app_my_phone')[-1]['data']['group'] == 'ha_warning'


async def test_dismissal_clears_every_phone_of_a_group(tmp_path):
    e = await make(tmp_path, relay={'clear_service': 'notify.family'})
    try:
        await e.notify(title='Leak', message='Cellar', level='critical', target='all', data={'notif_id': 'leak'})
        await dismiss(e, 'sys_disp_leak')
        assert e.sent('notify.family')[-1] == {'message': 'clear_notification', 'data': {'tag': 'sys_disp_leak'}}
    finally:
        await e.close()


REPAIRS = {'repairs_title': 'Repairs to review'}
ENTRY_ID = '01KWH0Q6QETKEE8S6ETSF94954'


async def repair(env, issue_id, domain='demo', **kw):
    ir.async_create_issue(env.hass, domain, issue_id, is_fixable=False, severity=ir.IssueSeverity.WARNING,
                          translation_key='x', **kw)
    await env.drain()


def repair_messages(env):
    return [c for c in env.sent('notify.mobile_app_my_phone') if c['message'] != 'clear_notification']


def repair_clearings(env):
    return [c for c in env.sent('notify.mobile_app_my_phone')
            if c == {'message': 'clear_notification', 'data': {'tag': 'sys_disp_repairs'}}]


async def test_repairs_are_not_forwarded_without_a_title(env):
    await repair(env, 'old_yaml')
    assert env.sent('notify.mobile_app_my_phone') == []
    assert env.hass.states.get('automation.notifications_mobile_relay').attributes['last_triggered'] is None


async def test_new_repairs_send_one_list_cleared_when_none_is_left(tmp_path):
    e = await make(tmp_path, relay=REPAIRS)
    try:
        cleared = len(repair_clearings(e))
        await repair(e, 'old_yaml.2027_3')
        [push] = repair_messages(e)
        assert push['title'] == 'Repairs to review' and push['message'] == '• demo — old yaml 2027 3'
        assert push['data']['tag'] == 'sys_disp_repairs' and push['data']['url'] == '/config/repairs'
        assert push['data']['group'] == 'ha_info' and e.notifications() == {}
        # Changed or ignored: no new message.
        await repair(e, 'old_yaml.2027_3', breaks_in_ha_version='2027.3')
        assert len(repair_messages(e)) == 1
        await repair(e, f'config_entry_reauth_demo_{ENTRY_ID}')
        assert repair_messages(e)[-1]['message'] == '• demo — old yaml 2027 3\n• demo — config entry reauth demo'
        # One solved, one ignored: cleared only once nothing is left to do.
        ir.async_delete_issue(e.hass, 'demo', 'old_yaml.2027_3')
        await e.drain()
        assert len(repair_clearings(e)) == cleared
        ir.async_ignore_issue(e.hass, 'demo', f'config_entry_reauth_demo_{ENTRY_ID}', True)
        await e.drain()
        assert len(repair_clearings(e)) == cleared + 1 and len(repair_messages(e)) == 2
        # The same problem back later is sent again.
        e.now += timedelta(days=2)
        await repair(e, 'old_yaml.2027_3')
        assert len(repair_messages(e)) == 3
    finally:
        await e.close()


async def test_burst_of_repairs_is_one_message_of_limited_length(tmp_path):
    e = await make(tmp_path, relay=REPAIRS)
    try:
        for i in range(14):
            ir.async_create_issue(e.hass, 'demo', f'issue_{i}', is_fixable=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key='x')
        await e.drain()
        [push] = repair_messages(e)
        assert push['message'].splitlines()[-1] == '+ 4' and len(push['message'].splitlines()) == 11
    finally:
        await e.close()


@pytest.mark.parametrize('age,messages', [(120, 1), (7200, 0)])
async def test_repairs_created_while_home_assistant_starts(tmp_path, age, messages):
    """Created before the relay listens: sent if they are new, not if they were already there."""
    async def before(e):
        now, e.now = e.now, e.now - timedelta(seconds=age)
        await repair(e, 'removed_feature')
        e.now = now
    e = await make(tmp_path, relay=REPAIRS, before_start=before)
    try:
        assert len(repair_messages(e)) == messages and repair_clearings(e) == []
    finally:
        await e.close()


async def test_message_of_a_repair_gone_with_the_restart_is_cleared(tmp_path):
    e = await make(tmp_path, relay=REPAIRS)
    try:
        assert len(repair_clearings(e)) == 1 and repair_messages(e) == []
    finally:
        await e.close()


async def test_failed_mobile_delivery_can_be_retried(env):
    env.failing.add('notify.mobile_app_my_phone')
    await env.notify(title='Door', message='Open')
    env.failing.clear()
    await env.notify(advance=1, title='Door', message='Open')
    await env.notify(advance=1, title='Door', message='Open')
    assert len(env.sent('notify.mobile_app_my_phone')) == 2


async def test_missing_logbook_does_not_block_critical_delivery(env):
    env.hass.services.async_remove('logbook', 'log')
    await env.notify(title='Leak', message='Water', level='critical')
    assert len(env.sent('notify.mobile_app_my_phone')) == len(env.sent('smtp.send_message')) == 1
    assert len(env.sent('tts.speak')) == 2


async def test_critical_sonos_volume_is_scoped_to_clip(env):
    from urllib.parse import parse_qs, urlsplit
    from homeassistant.components.media_player import MediaPlayerEntityFeature
    from homeassistant.helpers.entity import entity_sources

    player = 'media_player.salon'
    entity_sources(env.hass)[player] = {'domain': 'sonos'}
    env.hass.states.async_set(player, 'playing', {'supported_features': MediaPlayerEntityFeature.MEDIA_ANNOUNCE})
    await env.notify(title='Door', message='A & B?', level='critical')
    [clip] = env.sent('media_player.play_media')
    assert clip['announce'] and clip['extra']['volume'] == 80 and clip['entity_id'] == [player]
    uri = urlsplit(clip['media_content_id'])
    assert (uri.scheme, uri.netloc, uri.path) == ('media-source', 'tts', '/tts.piper')
    assert parse_qs(uri.query)['message'] == ['Door. A & B?']
    assert not env.sent('media_player.volume_set')


# --- Monthly test -----------------------------------------------------------------------------

class Channel(NotifyEntity):
    """A real notification entity: Home Assistant dates it only when the send succeeds."""
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, name):
        self.entity_id, self._attr_name = f'notify.{name}', name.replace('_', ' ').capitalize()
        self.received, self.refuses = [], False

    async def async_send_message(self, message, title=None):
        if self.refuses:
            raise HomeAssistantError('refused')
        self.received.append((title, message))


async def monthly(tmp_path, channels=('phone', 'topic', 'mailbox'), **inputs):
    e = await make(tmp_path, monthly={'notify_entities': [f'notify.{c}' for c in channels], **inputs})
    e.hass.states.async_set('tts.piper', 'unknown', {'friendly_name': 'Piper'})
    e.hass.states.async_set('media_player.bureau', 'idle', {'friendly_name': 'Office speaker'})
    # The notify integration needs the web server: only its entities and its action are set up.
    component = EntityComponent(logging.getLogger('notify'), 'notify', e.hass)
    component.async_register_entity_service('send_message', {'message': cv.string, 'title': cv.string}, '_async_send_message')
    e.channels = {c: Channel(c) for c in channels}
    await component.async_add_entities(e.channels.values())
    await e.drain()

    async def run(skip=True):
        before = len(e.sent('notify.mobile_app_my_phone'))
        await e.hass.services.async_call('automation', 'trigger', {
            'entity_id': 'automation.notifications_monthly_test', 'skip_condition': skip}, blocking=True)
        await e.drain()
        return e.sent('notify.mobile_app_my_phone')[before:]
    e.run = run
    return e


async def test_monthly_test_when_everything_works(tmp_path):
    e = await monthly(tmp_path)
    try:
        [result] = await e.run()
        for channel in e.channels.values():
            assert channel.received == [('Monthly test of the alerts', 'This channel works. Nothing to do.')]
        assert result['title'] == 'Monthly test: everything works' and result['data']['group'] == 'ha_info'
        assert result['message'].startswith('✅ Phone, Topic, Mailbox, ') and result['message'].endswith('Piper')
        assert '❌' not in result['message'] and e.sent('tts.speak') == []
        assert result['data']['tag'] == 'sys_disp_monthly_test'
    finally:
        await e.close()


async def test_monthly_test_names_what_does_not_work(tmp_path):
    e = await monthly(tmp_path)
    try:
        assert '❌' not in (await e.run())[0]['message']
        # Refused by the service, although an earlier send succeeded; speaker switched off.
        e.now += timedelta(days=28)
        e.channels['topic'].refuses = True
        e.hass.states.async_set('media_player.bureau', 'unavailable', {'friendly_name': 'Office speaker'})
        [result] = await e.run()
        assert result['title'].startswith('⚠️') and result['data']['group'] == 'ha_warning'
        assert result['message'].splitlines()[0] == '❌ Topic, Office speaker'
        assert '✅ Phone, Mailbox, ' in result['message'] and result['data']['url'] == '/config/logs'
        assert len(e.channels['mailbox'].received) == 2
    finally:
        await e.close()


async def test_monthly_test_reports_missing_entities_label_and_speech_engine(tmp_path):
    e = await monthly(tmp_path, channels=('phone', 'topic'), tts_entity='tts.gone', speaker_label='gone',
                      notify_entities=['notify.phone', 'notify.removed', 'notify.topic'])
    try:
        e.channels['phone']._attr_available = False
        e.channels['phone'].async_write_ha_state()
        [result] = await e.run()
        assert result['message'] == '❌ Phone, notify.removed, tts.gone, gone\n✅ Topic'
    finally:
        await e.close()


async def test_monthly_test_without_speech(tmp_path):
    e = await monthly(tmp_path, tts_entity='', speaker_label='')
    try:
        assert (await e.run())[0]['message'] == '✅ Phone, Topic, Mailbox'
    finally:
        await e.close()


async def test_monthly_test_runs_once_a_month_and_catches_up(tmp_path):
    e = await monthly(tmp_path)
    try:
        def day(month, number):
            e.now = datetime(2027, month, number, 11, 0, tzinfo=UTC)
        ran = []
        # Every day of three months; Home Assistant stopped on Wednesday 3 February.
        for month, length in [(1, 31), (2, 28), (3, 31)]:
            for number in range(1, length + 1):
                day(month, number)
                if (month, number) != (2, 3) and await e.run(skip=False):
                    ran.append((month, number))
        assert ran == [(1, 6), (2, 10), (3, 3)]
    finally:
        await e.close()
