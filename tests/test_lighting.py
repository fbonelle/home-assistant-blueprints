# SPDX-License-Identifier: GPL-3.0-only
"""Native Home Assistant: the lighting blueprints with real lights and timers.

The automations are created from the published blueprints. Lights are real light entities
that record every command and update their state like a ZHA lamp does. Only the Zigbee
radio is simulated: remote presses are zha_event events with the payloads produced by the
zha-quirks profiles of the remotes in the house.
"""
import asyncio
import copy
import enum
import logging
from pathlib import Path

import pytest
import pytest_asyncio

from homeassistant import core, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.components.light import ColorMode, LightEntity, LightEntityFeature
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component
from homeassistant.util import color as color_util
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / 'blueprints/automation/lighting'
ZHA_REMOTES = ['hue_dimmer_remote.yaml', 'hue_tap_dial_remote.yaml',
           'ikea_on_off_switch.yaml', 'ikea_5_button_remote.yaml',
           'ikea_styrbar_remote.yaml', 'ewelink_button.yaml', 'aqara_button.yaml']
REMOTES = ZHA_REMOTES + ['ikea_bilresa_dual_button.yaml']
ALL = REMOTES + ['auto_off.yaml']
REMOTE = 'a' * 32
OTHER = 'b' * 32


class Lamp(LightEntity):
    """A lamp that applies commands immediately, like ZHA's optimistic state."""

    _attr_should_poll = False

    def __init__(self, name, modes, kelvin=(2000, 6500), brightness=128, on=True, xy_error=0.0):
        self.entity_id = f'light.{name}'
        self._attr_name = name
        self._attr_unique_id = name
        self._attr_supported_color_modes = set(modes)
        self._attr_supported_features = LightEntityFeature.TRANSITION | LightEntityFeature.EFFECT
        self._attr_effect_list = ['off', 'colorloop']
        self._attr_effect = 'off'
        # Offset added to the reported colour, like a bulb that cannot render it exactly.
        self.xy_error = xy_error
        self._attr_min_color_temp_kelvin, self._attr_max_color_temp_kelvin = kelvin
        self._attr_is_on = on
        self._attr_brightness = brightness if ColorMode.ONOFF not in modes else None
        self._attr_color_mode = (ColorMode.XY if ColorMode.XY in modes else
                                 ColorMode.COLOR_TEMP if ColorMode.COLOR_TEMP in modes else
                                 ColorMode.ONOFF if ColorMode.ONOFF in modes else ColorMode.BRIGHTNESS)
        self._attr_xy_color = color_util.color_hs_to_xy(38, 53) if ColorMode.XY in modes else None
        self._attr_color_temp_kelvin = 3000 if ColorMode.COLOR_TEMP in modes else None
        self._attr_available = True
        self.calls = []

    async def async_turn_on(self, **kwargs):
        self.calls.append(('on', copy.deepcopy(kwargs)))
        self._attr_is_on = True
        if 'brightness' in kwargs and self._attr_brightness is not None:
            self._attr_brightness = kwargs['brightness']
        if 'rgb_color' in kwargs:
            kwargs = dict(kwargs, xy_color=color_util.color_RGB_to_xy(*kwargs['rgb_color']))
        if 'hs_color' in kwargs:
            kwargs = dict(kwargs, xy_color=color_util.color_hs_to_xy(*kwargs['hs_color']))
        if 'xy_color' in kwargs:
            x, y = kwargs['xy_color']
            self._attr_xy_color = (round(x + self.xy_error, 4), round(y + self.xy_error, 4))
            self._attr_color_mode = ColorMode.XY
        if 'effect' in kwargs:
            self._attr_effect = kwargs['effect']
        if 'color_temp_kelvin' in kwargs:
            self._attr_color_temp_kelvin = kwargs['color_temp_kelvin']
            self._attr_color_mode = ColorMode.COLOR_TEMP
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self.calls.append(('off', copy.deepcopy(kwargs)))
        self._attr_is_on = False
        self.async_write_ha_state()


class ZhaLight(Lamp):
    """A ZHA lamp or light group, with the level choice of the zha library (2.5.2).

    ZHA saves the brightness at each switch-off (off_brightness) and reuses it by itself only
    after a switch-off with a transition (off_with_transition). Otherwise a switch-on with a
    transition, or with a color while off, and no brightness is sent at the group's own
    brightness, which a group no longer has while off: ZHA then sends 254. A plain switch-on
    sends the On command, and each bulb resumes its own level. A switch-on made elsewhere
    clears the saved level.
    """

    def __init__(self, name, modes, brightness=64, on=True, group=True):
        super().__init__(name, modes, brightness=brightness, on=on)
        self.off_with_transition = False
        self.off_brightness = None
        self.bulb_level = brightness
        # A single ZHA lamp keeps its brightness while off; only a group loses it.
        self.is_group = group

    @property
    def extra_state_attributes(self):
        attributes = {'off_with_transition': self.off_with_transition, 'off_brightness': self.off_brightness}
        if self.is_group:
            attributes['group_entities'] = [f'{self.entity_id}_member_1', f'{self.entity_id}_member_2']
        return attributes

    async def async_turn_on(self, **kwargs):
        transition = kwargs.get('transition')
        brightness = kwargs.get('brightness')
        colour = any(key in kwargs for key in ('xy_color', 'hs_color', 'rgb_color', 'color_temp_kelvin'))
        was_on = self._attr_is_on
        if brightness is None and self.off_with_transition and self.off_brightness is not None:
            brightness = self.off_brightness
        if brightness is not None:
            level = min(254, brightness)
        elif transition is not None or (colour and not was_on):
            level = (self._attr_brightness if was_on or not self.is_group else None) or 254
        else:
            level = self._attr_brightness if was_on else self.bulb_level
        self.off_with_transition = False
        self.off_brightness = None
        await super().async_turn_on(**kwargs)
        self._attr_brightness = self.bulb_level = level
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        if not self.off_with_transition:
            self.off_brightness = self._attr_brightness
        if 'transition' in kwargs:
            # A move to level 0 leaves the bulbs at the minimum level.
            self.off_with_transition = True
            self.bulb_level = 1
        await super().async_turn_off(**kwargs)

    def switched_off_elsewhere(self):
        """Off by a report (wall switch, bound remote): ZHA keeps no saved level."""
        self._attr_is_on = False
        self.off_with_transition = False
        self.off_brightness = None
        self.async_write_ha_state()


class Env:
    async def setup(self, path, start=True):
        self.hass = core.HomeAssistant(str(path))
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config.async_set_time_zone('Europe/Paris')
        loader.async_setup(self.hass)
        assert await async_load_base_functionality(self.hass)
        texts = {'memory': {'min': 0, 'max': 255}, 'short_memory': {'min': 0, 'max': 100}}
        # logger and system_log are always loaded by Home Assistant; no logger configuration.
        for component, config in [('homeassistant', {}), ('system_log', {}), ('logger', {}), ('persistent_notification', {}),
                                  ('input_text', {'input_text': texts}),
                                  ('input_boolean', {'input_boolean': {'flag': {}}}),
                                  ('timer', {'timer': {'corridor': {'duration': 180}}}), ('light', {})]:
            assert await async_setup_component(self.hass, component, config)
        self.lamps = {
            'color': Lamp('color', [ColorMode.XY, ColorMode.COLOR_TEMP], (1801, 6535)),
            'xy': Lamp('xy', [ColorMode.XY]),
            'white': Lamp('white', [ColorMode.COLOR_TEMP], (2202, 4000)),
            'plain': Lamp('plain', [ColorMode.BRIGHTNESS]),
            'stairs': Lamp('stairs', [ColorMode.ONOFF], on=False),
            'one': Lamp('one', [ColorMode.BRIGHTNESS], on=False),
            'two': Lamp('two', [ColorMode.BRIGHTNESS], on=False),
            'three': Lamp('three', [ColorMode.BRIGHTNESS], on=False),
            'zgroup': ZhaLight('zgroup', [ColorMode.XY]),
            'zlamp': ZhaLight('zlamp', [ColorMode.BRIGHTNESS], group=False),
        }
        await self.hass.data['light'].async_add_entities(list(self.lamps.values()))
        target = path / 'blueprints/automation/local'
        target.mkdir(parents=True)
        for name in ALL:
            (target / name).write_text((FOLDER / name).read_text())
        if start:
            await self.hass.async_start()
            await self.hass.async_block_till_done()
        return self

    async def automation(self, blueprint, **inputs):
        config = dict(id='under_test', alias='Under test',
                      use_blueprint=dict(path=f'local/{blueprint}', input=dict(inputs)))
        if 'automation' in self.hass.config.components:
            raise AssertionError('One automation per test environment')
        assert await async_setup_component(self.hass, 'automation', {'automation': [config]})
        await self.hass.async_block_till_done()
        if self.hass.is_running:
            assert self.hass.states.get('automation.under_test').state == 'on'
        for lamp in self.lamps.values():
            lamp.calls.clear()

    async def press(self, command, args=None, params=None, device=REMOTE, settle=.05, time_fired=None,
                    spacing=None, **extra):
        """Fire a ZHA event. settle=None waits until the run is over; spacing then adds a real gap
        before the next gesture, as a person would (the duplicate filter is time-based)."""
        self.hass.bus.async_fire('zha_event', dict(device_id=device, command=command,
                                                   args=[] if args is None else args,
                                                   params={} if params is None else params, **extra),
                                 time_fired=time_fired)
        await self.hass.async_block_till_done() if settle is None else await asyncio.sleep(settle)
        if spacing:
            await asyncio.sleep(spacing)

    def last_run(self):
        """Time recorded by Home Assistant for the last run, as a timestamp. A press dated from it
        does not depend on the speed of the machine."""
        return self.hass.states.get('automation.under_test').attributes['last_triggered'].timestamp()

    def state(self, name):
        return self.hass.states.get(f'light.{name}')

    def memory(self):
        import json
        raw = self.hass.states.get('input_text.memory').state
        return json.loads(raw[4:]) if raw.startswith('lr1:') else None

    def notification(self):
        from homeassistant.components.persistent_notification import _async_get_or_create_notifications
        notes = _async_get_or_create_notifications(self.hass)
        return ' '.join(n['title'] + ' ' + n['message'] for n in notes.values())

    def pct(self, name):
        state = self.state(name)
        return round(state.attributes['brightness'] / 2.55) if state.state == 'on' else 0


@pytest_asyncio.fixture
async def env(tmp_path):
    environment = await Env().setup(tmp_path)
    yield environment
    await environment.hass.async_stop(force=True)


# ---------------------------------------------------------------- schemas and defaults

@pytest.mark.parametrize('name', ALL)
def test_published_blueprints_pass_native_schema(name):
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    import versioning
    data = load_yaml(str(FOLDER / name))
    BLUEPRINT_SCHEMA(data)
    blueprint = Blueprint(data, expected_domain='automation', schema=BLUEPRINT_SCHEMA)
    assert blueprint.metadata['homeassistant']['min_version'] == versioning.minimum_ha()
    version = (ROOT / 'src/lighting/VERSION').read_text().strip()
    assert blueprint.metadata['name'].endswith(f'— {version}')
    assert blueprint.metadata['source_url'].endswith(name)


@pytest.mark.parametrize('name', REMOTES)
def test_every_default_action_exists_and_holds_only_on_holds(name):
    inputs = Blueprint(load_yaml(str(FOLDER / name)), expected_domain='automation',
                       schema=BLUEPRINT_SCHEMA).inputs
    choices = {k: v for k, v in inputs.items() if k.endswith('_action')}
    assert choices
    for key, spec in choices.items():
        options = [o['value'] for o in spec['selector']['select']['options']]
        assert spec['default'] in options
        holds = [o for o in options if o.endswith('_hold')]
        assert bool(holds) == key.endswith('_hold_action'), key
        assert key.replace('_action', '_custom') in inputs
    labels = {o['value']: o['label'] for spec in choices.values() for o in spec['selector']['select']['options']}
    engine = load_yaml(str(ROOT / 'src/lighting/engine.yaml'))
    assert all(set(row) <= {'value', 'label', 'hold_only'} for row in engine['actions_catalog'])
    assert labels['toggle_level'] == 'Toggle, turning on at the on level'
    assert len(set(labels.values())) == len(labels)
    palette = inputs['palette']
    if name == 'ikea_styrbar_remote.yaml':
        assert len(palette['default']) == 16 and palette['default'][0] == 'ha_warm'
    else:
        assert len(palette['default']) == 21 and palette['default'][0] == 'default'
    assert len(palette['selector']['select']['options']) == 44


def test_examples_reference_published_blueprints_and_valid_actions():
    examples = load_yaml(str(ROOT / 'examples/lighting/automations.yaml'))
    assert len(examples) == 10
    ids = [e['id'] for e in examples]
    assert len(ids) == len(set(ids))
    for example in examples:
        path = example['use_blueprint']['path']
        assert path.startswith('fbonelle/')
        blueprint = Blueprint(load_yaml(str(FOLDER / path.split('/')[-1])), expected_domain='automation',
                              schema=BLUEPRINT_SCHEMA)
        BlueprintInputs(blueprint, example).validate()
        for key, value in example['use_blueprint']['input'].items():
            assert key in blueprint.inputs, (example['id'], key)
            if key.endswith('_action'):
                options = [o['value'] for o in blueprint.inputs[key]['selector']['select']['options']]
                assert value in options, (example['id'], key, value)


# ---------------------------------------------------------------- Philips Hue Dimmer

async def test_hue_dimmer_buttons_and_release_noise(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain')
    await env.press('on_press', settle=None)
    assert env.state('plain').state == 'off'
    # The short release that follows every press is ignored and never re-runs the toggle.
    await env.press('on_short_release', settle=None)
    assert env.state('plain').state == 'off'
    await env.press('up_press', settle=None)
    assert env.pct('plain') == 10, 'Plus on an off lamp switches it on at one step'
    await env.press('up_press', settle=None)
    assert env.pct('plain') == 20
    await env.press('off_press', settle=None)
    assert env.pct('plain') == 100
    await env.press('down_press', settle=None)
    assert env.pct('plain') == 90


async def test_hue_hold_is_one_step_per_repeated_event(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain')
    for _ in range(3):
        await env.press('up_hold', settle=None)
    assert abs(env.pct('plain') - 80) <= 1, 'Three steps of 10 % from about 50 %'
    assert len(env.lamps['plain'].calls) == 3
    await env.press('up_long_release', settle=None)
    await asyncio.sleep(.6)
    assert len(env.lamps['plain'].calls) == 3


async def test_dimming_stops_at_minimum_and_never_switches_off(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain', min_pct=5)
    for _ in range(15):
        await env.press('down_press', settle=None)
    assert env.state('plain').state == 'on'
    assert env.pct('plain') == 5
    calls = len(env.lamps['plain'].calls)
    await env.press('down_press', settle=None)
    assert len(env.lamps['plain'].calls) == calls, 'No command once the minimum is reached'


async def test_down_on_off_lamp_does_nothing(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.stairs')
    await env.press('down_press', settle=None)
    assert env.lamps['stairs'].calls == []


async def test_other_remote_and_unknown_events_are_ignored(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain')
    await env.press('on_press', device=OTHER, settle=None)
    await env.press('attribute_updated', args={'attribute_id': 0, 'value': False}, settle=None)
    await env.press('recall', args=[1, 0], settle=None)
    assert env.lamps['plain'].calls == []


async def test_unavailable_lamp_receives_nothing(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain')
    env.lamps['plain']._attr_available = False
    env.lamps['plain'].async_write_ha_state()
    await env.press('on_press', settle=None)
    assert env.lamps['plain'].calls == []


async def test_custom_action_receives_gesture(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain',
                         hue_hold_action='custom',
                         hue_hold_custom=[{'action': 'input_boolean.turn_on', 'target': {'entity_id': 'input_boolean.flag'}},
                                          {'event': 'custom_seen', 'event_data': {'gesture': '{{ gesture }}'}}])
    seen = []
    env.hass.bus.async_listen('custom_seen', lambda event: seen.append(event.data['gesture']))
    await env.press('off_hold', settle=None)
    assert env.hass.states.get('input_boolean.flag').state == 'on'
    assert seen == ['hue_hold']
    assert env.lamps['plain'].calls == []


async def test_unknown_action_value_is_treated_as_none(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain',
                         power_press_action='explode')
    await env.press('on_press', settle=None)
    assert env.lamps['plain'].calls == []


# ---------------------------------------------------------------- IKEA 5 buttons

async def test_ikea_5_buttons_center_and_steps(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.color')
    await env.press('toggle', settle=None)
    assert env.state('color').state == 'off'
    await env.press('step_with_on_off', params={'step_mode': 0}, settle=None)
    assert env.pct('color') == 20
    await env.press('step', params={'step_mode': 1}, settle=None)
    assert env.pct('color') == 1 and env.state('color').state == 'on'
    # Recent firmware: long press on the centre is « release » with a zero first parameter.
    await env.press('release', args=[0], params={'param1': 0}, settle=None)
    state = env.state('color')
    assert env.pct('color') == 100
    hue, saturation = state.attributes['hs_color']
    assert abs(hue - 38) < 1.5 and abs(saturation - 53) < 1.5
    assert env.lamps['color'].calls[-1][1]['transition'] == .5


async def test_ikea_old_firmware_center_hold(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.plain')
    await env.press('move_to_level_with_on_off', args=[254, 0], settle=None)
    assert env.pct('plain') == 100


async def test_presets_follow_each_lamp_colour(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.color')
    # The lamp shows « Warm amber » (index 13): next is « Pale pink », previous is « Peach ».
    await env.lamps['color'].async_turn_on(hs_color=(28.308, 76.471))
    await env.press('press', args=[256, 13, 0], params={'param1': 256, 'param2': 13, 'param3': 0}, settle=None)
    assert env.lamps['color'].calls[-1][1]['xy_color'] == pytest.approx(color_util.color_hs_to_xy(316.957, 18.039), abs=1e-3)
    await env.press('press', args=[257, 13, 0], settle=None)
    await env.press('press', args=[257, 13, 0], settle=None)
    assert env.lamps['color'].calls[-1][1]['xy_color'] == pytest.approx(color_util.color_hs_to_xy(16.897, 68.235), abs=1e-3)


async def test_preset_from_off_lamp_starts_at_first_and_wraps(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.xy',
                         palette=['blue', 'lime'])
    await env.lamps['xy'].async_turn_off()
    await env.press('press', args=[256, 13, 0], settle=None)
    assert env.state('xy').state == 'on'
    assert env.lamps['xy'].calls[-1][1]['xy_color'] == pytest.approx(color_util.color_hs_to_xy(247.559, 49.804), abs=1e-3)
    await env.press('press', args=[256, 13, 0], settle=None)
    await env.press('press', args=[256, 13, 0], settle=None)
    assert env.lamps['xy'].calls[-1][1]['xy_color'] == pytest.approx(color_util.color_hs_to_xy(247.559, 49.804), abs=1e-3)


async def test_hold_loop_is_bounded_and_stopped_by_release(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.plain',
                         hold_interval=0.2, hold_step_pct=2, hold_limit=2)
    await env.press('move_with_on_off', params={'move_mode': 0}, settle=.5)
    # Noise from the same remote never interrupts the hold.
    await env.press('attribute_updated', args={'attribute_id': 0, 'value': True}, settle=.3)
    running = len(env.lamps['plain'].calls)
    assert running >= 3
    await env.press('stop_with_on_off', settle=.6)
    stopped = len(env.lamps['plain'].calls)
    assert stopped <= running + 1
    await asyncio.sleep(.5)
    assert len(env.lamps['plain'].calls) == stopped
    assert env.lamps['plain'].calls[-1][1]['transition'] == .2


async def test_lost_release_ends_at_hold_limit(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.plain',
                         hold_interval=0.2, hold_step_pct=1, hold_limit=2)
    await env.press('move', params={'move_mode': 1}, settle=2.6)
    calls = len(env.lamps['plain'].calls)
    assert 8 <= calls <= 10
    await asyncio.sleep(.6)
    assert len(env.lamps['plain'].calls) == calls


async def test_hold_stops_at_full_brightness(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.plain',
                         hold_interval=0.2, hold_step_pct=30, hold_limit=10)
    await env.press('move_with_on_off', settle=1.5)
    assert env.pct('plain') == 100
    assert len(env.lamps['plain'].calls) == 2
    assert env.hass.states.get('automation.under_test').attributes['current'] == 0


async def test_lateral_hold_cycles_presets(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.color',
                         preset_hold_interval=0.2, hold_limit=2, palette=['blue', 'lime', 'yellow'])
    await env.lamps['color'].async_turn_on(hs_color=(247.559, 49.804))
    env.lamps['color'].calls.clear()
    await env.press('hold', args=[3328, 0], params={'param1': 3328, 'param2': 0}, settle=.5)
    await env.press('release', args=[5], params={'param1': 5}, settle=.3)
    expected = [color_util.color_hs_to_xy(*hs) for hs in [(75.821, 78.824), (65.647, 66.667), (247.559, 49.804)]]
    got = [call[1]['xy_color'] for call in env.lamps['color'].calls]
    assert got == [pytest.approx(x, abs=1e-3) for x in expected[:len(got)]]
    assert 2 <= len(got) <= 3


async def test_white_lamp_temperature_is_bounded_in_kelvin(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.white',
                         left_press_action='warmer', right_press_action='cooler', kelvin_step=500)
    await env.press('press', args=[256, 13, 0], settle=None)
    assert env.state('white').attributes['color_temp_kelvin'] == 3500
    await env.press('press', args=[256, 13, 0], settle=None)
    await env.press('press', args=[256, 13, 0], settle=None)
    assert env.state('white').attributes['color_temp_kelvin'] == 4000
    calls = len(env.lamps['white'].calls)
    await env.press('press', args=[256, 13, 0], settle=None)
    assert len(env.lamps['white'].calls) == calls, 'No command at the coldest white'
    await env.press('press', args=[257, 13, 0], settle=None)
    assert env.state('white').attributes['color_temp_kelvin'] == 3500
    # Reference colour of a white-only lamp: reference white bounded to the lamp range.
    await env.press('release', args=[0], settle=None)
    assert env.state('white').attributes['color_temp_kelvin'] == 2500
    assert env.pct('white') == 100


def white_xy(kelvin):
    """Color shown by a lamp without an adjustable white for this temperature."""
    return color_util.color_hs_to_xy(*color_util.color_temperature_to_hs(kelvin))


@pytest.mark.parametrize('step', [100, 250, 500])
@pytest.mark.parametrize(('action', 'start', 'end'), [('cooler', 2000, 6500), ('warmer', 6500, 2000)])
async def test_white_changes_step_by_step_on_a_color_lamp(env, action, start, end, step):
    """A lamp without an adjustable white shows whites as colors and reports no temperature."""
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.xy',
                         right_press_action=action, kelvin_step=step)
    await env.hass.services.async_call('light', 'turn_on', {'entity_id': 'light.xy', 'color_temp_kelvin': start},
                                       blocking=True)
    assert env.state('xy').attributes.get('color_temp_kelvin') is None
    env.lamps['xy'].calls.clear()
    steps = 4500 // step
    for _ in range(steps + 3):
        await env.press('press', args=[256, 13, 0], settle=None)
    shown = [call[1]['xy_color'][0] for call in env.lamps['xy'].calls]
    # Always forward, up to the end of the range and no further. The temperature is deduced from
    # the color: one step more or less than with an adjustable white.
    assert shown == sorted(shown, reverse=action == 'cooler') and len(set(shown)) == len(shown)
    assert steps - 1 <= len(shown) <= steps + 1
    assert env.lamps['xy'].calls[-1][1]['xy_color'] == pytest.approx(white_xy(end), abs=2e-3)
    first = start + (step if action == 'cooler' else -step)
    assert env.lamps['xy'].calls[0][1]['xy_color'] == pytest.approx(white_xy(first), abs=4e-3)


async def test_white_change_from_a_real_color_starts_at_the_reference_white(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.xy',
                         right_press_action='cooler', kelvin_step=500, reference_kelvin=2500)
    for rgb in [[255, 0, 0], [0, 0, 255], [0, 255, 0], [255, 0, 255]]:
        await env.hass.services.async_call('light', 'turn_on', {'entity_id': 'light.xy', 'rgb_color': rgb}, blocking=True)
        await env.press('press', args=[256, 13, 0], settle=None)
        assert env.lamps['xy'].calls[-1][1]['xy_color'] == pytest.approx(white_xy(3000), abs=1e-3), rgb


async def test_white_change_from_a_neutral_white(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.xy',
                         left_press_action='warmer', right_press_action='cooler', kelvin_step=500)
    await env.hass.services.async_call('light', 'turn_on', {'entity_id': 'light.xy', 'rgb_color': [255, 255, 255]},
                                       blocking=True)
    calls = len(env.lamps['xy'].calls)
    await env.press('press', args=[256, 13, 0], settle=None)
    assert len(env.lamps['xy'].calls) == calls, 'Already the coldest white'
    await env.press('press', args=[257, 13, 0], settle=None)
    assert env.lamps['xy'].calls[-1][1]['xy_color'] == pytest.approx(white_xy(6000), abs=1e-3)


async def test_held_white_change_stops_at_the_limit_of_a_color_lamp(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.xy',
                         right_hold_action='cooler_hold', kelvin_step=1000, preset_hold_interval=0.2, hold_limit=5)
    await env.press('hold', args=[3328, 0], params={'param1': 3328, 'param2': 0}, settle=2)
    calls = len(env.lamps['xy'].calls)
    assert 3 <= calls <= 6
    await asyncio.sleep(.6)
    assert len(env.lamps['xy'].calls) == calls


# ---------------------------------------------------------------- settings and actions without a default use

async def test_level_action_turns_on_at_the_on_level_with_the_fade(env):
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain',
                         power_press_action='level', on_level_pct=30, transition=0.5)
    await env.lamps['plain'].async_turn_off()
    env.lamps['plain'].calls.clear()
    await env.press('on_press', settle=None)
    assert env.pct('plain') == 30
    assert env.lamps['plain'].calls[-1][1]['transition'] == 0.5
    # Already on at another level: « level » sets the on level again.
    await env.lamps['plain'].async_turn_on(brightness=255)
    await env.press('on_press', settle=None)
    assert env.pct('plain') == 30


async def test_custom_brightness_step(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.plain', step_pct=5)
    assert env.pct('plain') == 50
    await env.press('step_with_on_off', args=[0, 43, 5], settle=None)
    assert env.pct('plain') == 55
    await env.press('step', args=[1, 43, 5], settle=None)
    assert env.pct('plain') == 50


async def test_alternate_uses_custom_on_and_high_levels(env):
    await env.automation('ewelink_button.yaml', remote=REMOTE, light='light.plain',
                         on_level_pct=20, high_level_pct=80)
    await env.lamps['plain'].async_turn_off()
    for expected in [20, 80, 20]:
        await env.press('on', settle=None)  # Double click: alternate.
        assert env.pct('plain') == expected


@pytest.mark.parametrize('hold, action, limit', [(3329, 'warmer_hold', 2202), (3328, 'cooler_hold', 4000)])
async def test_continuous_white_change_is_bounded_and_stopped_by_release(env, hold, action, limit):
    side = 'left' if hold == 3329 else 'right'
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.white',
                         **{f'{side}_hold_action': action}, kelvin_step=250, preset_hold_interval=0.2,
                         hold_limit=2)
    await env.press('hold', args=[hold, 0], params={'param1': hold, 'param2': 0}, settle=.5)
    kelvins = [call[1]['color_temp_kelvin'] for call in env.lamps['white'].calls]
    assert len(kelvins) >= 2
    step = -250 if action == 'warmer_hold' else 250
    assert kelvins[:2] == [3000 + step, 3000 + 2 * step]
    await env.press('release', args=[5], params={'param1': 5}, settle=.3)
    stopped = len(env.lamps['white'].calls)
    await asyncio.sleep(.5)
    assert len(env.lamps['white'].calls) == stopped
    # Held to the end: the change stops at the limit of the lamp and never goes past it.
    await env.press('hold', args=[hold, 0], params={'param1': hold, 'param2': 0}, settle=1.5)
    assert env.state('white').attributes['color_temp_kelvin'] == limit
    assert all(min(2202, limit) <= c[1]['color_temp_kelvin'] <= max(4000, limit) for c in env.lamps['white'].calls)


async def test_hold_without_smoothing_sends_steps_without_fade(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.plain',
                         hold_interval=0.2, hold_step_pct=5, hold_limit=2, smooth_dimming=False)
    await env.press('move_with_on_off', params={'move_mode': 0}, settle=.5)
    await env.press('stop_with_on_off', settle=.3)
    steps = [call for call in env.lamps['plain'].calls if 'brightness' in call[1]]
    assert len(steps) >= 2
    assert all(call[1].get('transition', 0) == 0 for call in steps)


# ---------------------------------------------------------------- IKEA on/off switch

async def test_ikea_on_off_switch(env):
    await env.automation('ikea_on_off_switch.yaml', remote=REMOTE, light='light.plain',
                         hold_interval=0.2, hold_limit=2)
    await env.press('off', cluster_id=6, endpoint_id=1, settle=None)
    assert env.state('plain').state == 'off'
    assert env.lamps['plain'].calls[-1] == ('off', {'transition': 1})
    await env.press('on', cluster_id=6, endpoint_id=1, settle=None)
    assert env.state('plain').state == 'on'
    await env.press('move_with_on_off', params={'move_mode': 0}, settle=.5)
    assert env.pct('plain') >= 70
    await env.press('stop', settle=.4)
    level = env.pct('plain')
    await asyncio.sleep(.5)
    assert env.pct('plain') == level


# ---------------------------------------------------------------- eWeLink button

async def test_ewelink_single_and_double_click(env):
    await env.automation('ewelink_button.yaml', remote=REMOTE, light='light.plain')
    await env.press('toggle', settle=None)
    assert env.state('plain').state == 'off'
    await env.press('toggle', settle=None)
    assert env.pct('plain') == 25
    await env.press('on', settle=None)
    assert env.pct('plain') == 100
    await env.press('on', settle=None)
    assert env.pct('plain') == 25
    await env.lamps['plain'].async_turn_off()
    await env.press('on', settle=None)
    assert env.pct('plain') == 25


async def test_ewelink_state_reports_never_switch_the_garden(env):
    await env.automation('ewelink_button.yaml', remote=REMOTE, light='light.plain')
    for value in [False, 1, True, 0]:
        await env.press('attribute_updated', args={'attribute_id': 0, 'attribute_name': 'on_off', 'value': value},
                        cluster_id=6, settle=None)
    await env.press('off', settle=None)  # Long press: no action by default.
    assert env.lamps['plain'].calls == []


# ---------------------------------------------------------------- Aqara button

# Payloads of the zha-quirks SwitchAQ3B profile (lumi.remote.b1acn01): the button reports
# each gesture itself, with the raw value of its Multistate Input attribute in args.
AQARA_SINGLE = dict(command='single', args={'value': 1}, cluster_id=18, endpoint_id=1)
AQARA_DOUBLE = dict(command='double', args={'value': 2}, cluster_id=18, endpoint_id=1)
AQARA_HOLD = dict(command='hold', args={'value': 0}, cluster_id=18, endpoint_id=1)
AQARA_RELEASE = dict(command='release', args={'value': 255}, cluster_id=18, endpoint_id=1)


async def test_aqara_single_press_toggles_and_double_press_needs_no_memory(env):
    await env.automation('aqara_button.yaml', remote=REMOTE, light='light.plain',
                         double_press_action='full')
    await env.press(**AQARA_SINGLE, settle=None)
    assert env.state('plain').state == 'off'
    await env.press(**AQARA_SINGLE, settle=None)
    assert env.state('plain').state == 'on'
    # The firmware reports the double press itself: no memory helper, no prior single press.
    await env.press(**AQARA_DOUBLE, settle=None)
    assert env.pct('plain') == 100


async def test_aqara_defaults_leave_double_press_and_hold_unused(env):
    await env.automation('aqara_button.yaml', remote=REMOTE, light='light.plain')
    await env.press(**AQARA_DOUBLE, settle=None)
    await env.press(**AQARA_HOLD, settle=.3)
    await env.press(**AQARA_RELEASE, settle=None)
    assert env.lamps['plain'].calls == []
    assert env.state('plain').state == 'on'


async def test_aqara_hold_runs_until_release(env):
    await env.automation('aqara_button.yaml', remote=REMOTE, light='light.plain',
                         button_hold_action='brighter_hold', hold_interval=0.2, hold_step_pct=2, hold_limit=2)
    await env.press(**AQARA_HOLD, settle=.5)
    running = len(env.lamps['plain'].calls)
    assert running >= 2
    await env.press(**AQARA_RELEASE, settle=.4)
    stopped = len(env.lamps['plain'].calls)
    assert stopped <= running + 1
    await asyncio.sleep(.5)
    assert len(env.lamps['plain'].calls) == stopped


async def test_aqara_lost_release_ends_at_hold_limit(env):
    await env.automation('aqara_button.yaml', remote=REMOTE, light='light.plain',
                         button_hold_action='dimmer_hold', hold_interval=0.2, hold_step_pct=1, hold_limit=1)
    await env.press(**AQARA_HOLD, settle=1.6)
    calls = len(env.lamps['plain'].calls)
    assert 3 <= calls <= 6
    await asyncio.sleep(.6)
    assert len(env.lamps['plain'].calls) == calls


async def test_aqara_unknown_values_and_other_devices_are_ignored(env):
    await env.automation('aqara_button.yaml', remote=REMOTE, light='light.plain')
    # A shake (other Aqara model), an attribute report and another device's press do nothing.
    await env.press('shake', args={'value': 18}, cluster_id=18, settle=None)
    await env.press('attribute_updated', args={'attribute_id': 85, 'value': 1}, cluster_id=18, settle=None)
    await env.press(**dict(AQARA_SINGLE, device=OTHER), settle=None)
    assert env.lamps['plain'].calls == []


# ---------------------------------------------------------------- Philips Hue Tap Dial

async def test_tap_dial_buttons_and_duplicate_scene_events(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two', light_3='light.three')
    await env.press('button_2_press', args={'button': 'button_2', 'press_type': 'press'}, cluster_id=64512, settle=None)
    await env.press('recall', args=[40057, 0], params={'group_id': 40057, 'scene_id': 0}, cluster_id=5, settle=None)
    await env.press('button_2_short_release', settle=None)
    assert env.state('two').state == 'on'
    assert [len(env.lamps[n].calls) for n in ['one', 'two', 'three']] == [0, 1, 0]
    # Button 4 has no lamp: nothing happens and nothing fails.
    await env.press('button_4_press', settle=None)
    assert all(env.state(n).state == 'off' for n in ['one', 'three'])


async def test_tap_dial_rotation_follows_last_lamp_switched_on(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two', light_3='light.three', dial_scale=1)
    # Each gesture is fully processed before the next one (a following event would restart the
    # run), then followed by a real 0.15 s gap: the 100 ms duplicate filter is time-based.
    await env.press('button_1_press', settle=None, spacing=.15)
    await env.press('button_3_press', settle=None, spacing=.15)
    before = env.pct('three')
    # step_size is in brightness units (0-255): 51 is 20 %.
    await env.press('step_with_on_off', params={'step_mode': 'StepMode.Up', 'step_size': 51, 'transition_time': 4},
                    cluster_id=8, settle=None, spacing=.15)
    assert env.pct('three') == before + 20
    assert env.lamps['three'].calls[-1][1]['transition'] == 1
    await env.press('step_with_on_off', params={'step_mode': 1, 'step_size': 26}, settle=None, spacing=.15)
    assert abs(env.pct('three') - (before + 10)) <= 1
    # Lamp three switched off: the dial goes back to lamp one, still on.
    await env.press('button_3_press', settle=None, spacing=.15)
    level = env.pct('one')
    await env.press('step_with_on_off', params={'step_mode': 0, 'step_size': 51}, settle=None, spacing=.15)
    assert env.pct('one') == level + 20
    assert env.state('three').state == 'off'


async def test_tap_dial_with_all_lamps_off_wakes_last_used(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two')
    await env.press('button_2_press', settle=None, spacing=.15)
    await env.press('button_2_press', settle=None, spacing=.15)
    await env.press('step_with_on_off', params={'step_mode': 0, 'step_size': 51}, settle=None, spacing=.15)
    assert env.pct('two') == 20 and env.state('one').state == 'off'


# ---------------------------------------------------------------- Automatic switch-off

async def test_auto_off_with_timer(env):
    await env.automation('auto_off.yaml', entities=['light.stairs'], timer='timer.corridor')
    await env.lamps['stairs'].async_turn_on()
    await env.hass.async_block_till_done()
    timer = env.hass.states.get('timer.corridor')
    assert timer.state == 'active' and timer.attributes['duration'] == '0:03:00'
    await env.hass.services.async_call('timer', 'finish', {'entity_id': 'timer.corridor'}, blocking=True)
    await env.hass.async_block_till_done()
    assert env.state('stairs').state == 'off'


async def test_auto_off_manual_off_cancels_timer(env):
    await env.automation('auto_off.yaml', entities=['light.stairs'], timer='timer.corridor')
    await env.lamps['stairs'].async_turn_on()
    await env.hass.async_block_till_done()
    await env.lamps['stairs'].async_turn_off()
    await env.hass.async_block_till_done()
    assert env.hass.states.get('timer.corridor').state == 'idle'


async def test_auto_off_ignores_other_timers(env):
    await env.automation('auto_off.yaml', entities=['light.stairs'], timer='timer.corridor')
    await env.lamps['stairs'].async_turn_on()
    await env.hass.async_block_till_done()
    env.hass.bus.async_fire('timer.finished', {'entity_id': 'timer.other'})
    await env.hass.async_block_till_done()
    assert env.state('stairs').state == 'on'


async def test_auto_off_without_timer_and_partial_off(env):
    await env.automation('auto_off.yaml', entities=['light.stairs', 'light.one'],
                         duration={'hours': 0, 'minutes': 0, 'seconds': 1})
    await env.lamps['stairs'].async_turn_on()
    await env.lamps['one'].async_turn_on()
    await asyncio.sleep(.3)
    # One lamp switched off while the other stays on: the wait goes on.
    await env.lamps['one'].async_turn_off()
    await asyncio.sleep(1.2)
    assert env.state('stairs').state == 'off'


async def test_auto_off_without_timer_manual_off_cancels(env):
    await env.automation('auto_off.yaml', entities=['light.stairs'],
                         duration={'hours': 0, 'minutes': 0, 'seconds': 1})
    await env.lamps['stairs'].async_turn_on()
    await asyncio.sleep(.2)
    await env.lamps['stairs'].async_turn_off()
    await env.lamps['stairs'].async_turn_on()
    env.lamps['stairs'].calls.clear()
    await asyncio.sleep(.5)
    assert env.state('stairs').state == 'on', 'The wait restarted with the new switch-on'
    await asyncio.sleep(.8)
    assert env.state('stairs').state == 'off'


async def test_auto_off_start_rearms_forgotten_light(tmp_path):
    env = await Env().setup(tmp_path, start=False)
    try:
        await env.automation('auto_off.yaml', entities=['light.stairs'], timer='timer.corridor')
        env.lamps['stairs']._attr_is_on = True
        env.lamps['stairs'].async_write_ha_state()
        await env.hass.async_start()
        await env.hass.async_block_till_done()
        assert env.hass.states.get('timer.corridor').state == 'active'
    finally:
        await env.hass.async_stop(force=True)



class ZigpyEnum(int, enum.Enum):
    """Built like zigpy's enum8 (an int mixed into enum.Enum, not an IntEnum).

    str() and format() give « StepMode.Down », repr() gives « <StepMode.Down: 1> ».
    """

    def __format__(self, format_spec):
        return int.__format__(self, format_spec) if format_spec else f'{type(self).__name__}.{self.name}'

    __str__ = __format__


class StepMode(ZigpyEnum):
    """Stand-in for zigpy's LevelControl.StepMode, as ZHA puts it in zha_event params."""
    Up = 0
    Down = 1


class MoveMode(ZigpyEnum):
    Up = 0
    Down = 1


async def test_tap_dial_reads_zigpy_enum_params(env):
    """Real Hue Tap Dial event: step_mode is an enum and options are None."""
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two')
    await env.press('button_2_press', settle=None, spacing=.15)
    before = env.pct('two')
    real = {'step_mode': StepMode.Down, 'step_size': 51, 'transition_time': 4,
            'options_mask': None, 'options_override': None}
    await env.press('step_with_on_off', params=real, cluster_id=8, settle=None, spacing=.15)
    assert env.pct('two') == before - 20
    await env.press('step_with_on_off', params=dict(real, step_mode=StepMode.Up, step_size=102), settle=None, spacing=.15)
    assert env.pct('two') == before + 20


async def test_ikea_reads_zigpy_enum_params(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.color',
                         palette=['blue', 'lime'])
    await env.press('press', args=[256, 13, 0],
                    params={'param1': 256, 'param2': 13, 'param3': 0, 'extra': MoveMode.Down}, settle=None)
    assert env.lamps['color'].calls[-1][1]['xy_color'] == pytest.approx(
        color_util.color_hs_to_xy(247.559, 49.804), abs=1e-3)


@pytest.mark.parametrize('name', ZHA_REMOTES)
async def test_event_fields_render_as_plain_literals(env, name):
    """Home Assistant 2026.11 renders these variables to text before reading them back.

    zigpy enums print as « <StepMode.Down: 1> », which cannot be read back: the whole value
    would be lost. The text produced for args and params must therefore be a plain literal.
    """
    import ast
    from homeassistant.helpers.template import Template
    variables = load_yaml(str(FOLDER / name))['variables']
    data = {'command': 'step_with_on_off', 'args': [StepMode.Down, 32, 4],
            'params': {'step_mode': StepMode.Down, 'step_size': 32, 'transition_time': 4,
                       'options_mask': None, 'options_override': None, 'on_off': True, 'rate': 1.5}}

    class Event:
        pass
    event = Event()
    event.data = data
    context = {'trigger': {'event': event}}
    args = Template(variables['args'], env.hass).async_render(context, parse_result=False)
    params = Template(variables['params'], env.hass).async_render(context, parse_result=False)
    assert ast.literal_eval(args.strip()) == [1, 32, 4]
    assert ast.literal_eval(params.strip()) == {'step_mode': 1, 'step_size': 32, 'transition_time': 4,
                                                'options_mask': None, 'options_override': None,
                                                'on_off': True, 'rate': 1.5}
    hue_args = Template(variables['args'], env.hass).async_render(
        {'trigger': {'event': type('E', (), {'data': {'args': {'button': 'button_1', 'press_type': 'press',
                                                                'args': [1, 3145728]}}})()}}, parse_result=False)
    assert ast.literal_eval(hue_args.strip())['button'] == 'button_1'



async def test_tap_dial_drops_radio_duplicates(env):
    """Recorded on 15 November: button 2 received twice, 50 ms apart; then two rotation
    reports of opposite directions 5 ms apart. The second report is dated from the first run,
    so that a slow machine does not turn it into a new gesture."""
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two')
    await env.press('button_2_press', settle=None)
    await env.press('button_2_press', time_fired=env.last_run() + .05, settle=None)
    assert env.state('two').state == 'on' and len(env.lamps['two'].calls) == 1
    await env.lamps['two'].async_turn_on(brightness=round(20 * 2.55))
    await asyncio.sleep(.3)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 111}, settle=None)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Down, 'step_size': 26},
                    time_fired=env.last_run() + .005, settle=None)
    assert env.pct('two') == round(20 + 111 / 2.55)


async def test_dial_amplitude_is_converted_to_percent(env):
    """Recorded range of the dial: 8 (slow notch) to 226 (fast spin)."""
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one')
    await env.lamps['one'].async_turn_on(brightness=3)
    await asyncio.sleep(.3)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 8}, settle=None, spacing=.15)
    assert env.pct('one') == round(1.2 + 8 / 2.55)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 226}, settle=None, spacing=.15)
    assert env.pct('one') == 93



def follow(env, member, group):
    """Make `group` mirror `member` like a Zigbee group: same on/off state, written just
    after the member and with a context of its own (not the remote's)."""
    lamp = env.lamps[group]

    @callback
    def mirror(event):
        new = event.data['new_state']
        if new is None or (new.state == 'on') == lamp.is_on:
            return
        lamp._attr_is_on = new.state == 'on'
        lamp._context = None
        lamp.async_write_ha_state()
    return async_track_state_change_event(env.hass, [f'light.{member}'], mirror)


async def test_tap_dial_prefers_the_member_over_a_following_group(env):
    """Enzo's remote: button 2 drives a group, button 3 one of its members. Switching the
    member on switches the group state on just after; the dial must stay on the member."""
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two', light_3='light.three')
    follow(env, 'three', 'two')
    await env.press('button_3_press', settle=None, spacing=.15)
    assert env.state('two').state == 'on' and env.state('three').state == 'on'
    assert env.state('two').last_changed >= env.state('three').last_changed
    level = env.pct('three')
    calls = len(env.lamps['two'].calls)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 51}, settle=None, spacing=.15)
    assert env.pct('three') == level + 20 and len(env.lamps['two'].calls) == calls
    # Further notches stay on the member (its context is now the dial run's).
    await env.press('step_with_on_off', params={'step_mode': StepMode.Down, 'step_size': 26}, settle=None, spacing=.15)
    assert abs(env.pct('three') - (level + 10)) <= 1 and len(env.lamps['two'].calls) == calls


async def test_tap_dial_prefers_the_group_when_its_button_was_pressed(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two', light_3='light.three')
    follow(env, 'two', 'three')
    await env.press('button_2_press', settle=None, spacing=.15)
    assert env.state('three').last_changed >= env.state('two').last_changed
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 51}, settle=None, spacing=.15)
    assert len(env.lamps['two'].calls) == 2 and len(env.lamps['three'].calls) == 0


async def test_tap_dial_lamp_switched_on_later_elsewhere_comes_first(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two')
    await env.press('button_1_press', settle=None, spacing=.15)
    # Lamp two switched on from the app, more than 2 s later.
    await asyncio.sleep(2.1)
    await env.hass.services.async_call('light', 'turn_on', {'entity_id': 'light.two', 'brightness_pct': 30},
                                       blocking=True)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 51}, settle=None, spacing=.15)
    assert env.pct('two') == 50


async def test_tap_dial_never_chooses_an_unavailable_lamp(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.two')
    await env.press('button_1_press', settle=None, spacing=.15)
    await env.press('button_1_press', settle=None, spacing=.15)
    assert env.state('one').state == 'off'
    # Lamp two drops off the network after lamp one was used: the dial wakes lamp one.
    env.lamps['two']._attr_available = False
    env.lamps['two'].async_write_ha_state()
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 51}, settle=None, spacing=.15)
    assert env.pct('one') == 20 and len(env.lamps['two'].calls) == 0


async def test_tap_dial_ignores_unknown_direction(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one')
    await env.lamps['one'].async_turn_on(brightness=128)
    for mode in [None, 7, 'sideways']:
        await env.press('step_with_on_off', params={'step_mode': mode, 'step_size': 51}, settle=None, spacing=.15)
    await env.press('step_with_on_off', params={'step_size': 51}, settle=None, spacing=.15)
    assert len(env.lamps['one'].calls) == 1


async def test_debounce_without_memory_tolerates_late_bookkeeping(env):
    """The second report fired before the first run was recorded (Home Assistant busy)."""
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one')
    await env.lamps['one'].async_turn_on(brightness=round(20 * 2.55))
    await asyncio.sleep(.3)
    # Both reports were radioed 50 ms ago, 5 ms apart; the first run is recorded only now.
    fired = dt_util.utcnow().timestamp() - .05
    await env.press('step_with_on_off', params={'step_mode': StepMode.Up, 'step_size': 51},
                    time_fired=fired, settle=.03)
    await env.press('step_with_on_off', params={'step_mode': StepMode.Down, 'step_size': 26},
                    time_fired=fired + .005, settle=None, spacing=.15)
    assert env.pct('one') == 40



async def test_logging_sets_its_own_level_and_never_blocks_the_command(env, caplog):
    """INFO is hidden by default: the automation sets the level of its own logger."""
    logger = logging.getLogger('lighting_remote')
    logger.setLevel(logging.WARNING)
    await env.automation('hue_dimmer_remote.yaml', remote=REMOTE, light='light.plain', logging=True)
    with caplog.at_level(logging.NOTSET):
        logger.setLevel(logging.WARNING)
        await env.press('on_press', settle=.6)
    assert logger.level == logging.INFO
    assert any(r.name == 'lighting_remote' and r.levelno == logging.INFO for r in caplog.records)
    assert env.state('plain').state == 'off'

    from homeassistant.exceptions import HomeAssistantError

    async def broken(call):
        raise HomeAssistantError('Controlled log failure')
    env.hass.services.async_register('system_log', 'write', broken)
    await env.press('on_press', settle=.6)
    assert env.state('plain').state == 'on'


async def test_returning_lamp_preserves_active_timer(env):
    await env.automation('auto_off.yaml', entities=['light.stairs'], timer='timer.corridor')
    lamp = env.lamps['stairs']
    lamp._attr_available = False
    lamp.async_write_ha_state()
    await env.hass.services.async_call('timer', 'start', {
        'entity_id': 'timer.corridor', 'duration': 15,
    }, blocking=True)
    deadline = env.hass.states.get('timer.corridor').attributes['finishes_at']
    lamp._attr_available = True
    await lamp.async_turn_on()
    await env.hass.async_block_till_done()
    assert env.hass.states.get('timer.corridor').attributes['finishes_at'] == deadline


async def test_bilresa_matter_timestamps_and_native_gestures(env):
    from datetime import UTC, datetime

    buttons = ['event.bilresa_first', 'event.bilresa_second']
    for entity in buttons:
        env.hass.states.async_set(entity, 'unknown')
    await env.automation('ikea_bilresa_dual_button.yaml', button_1=buttons[0], button_2=buttons[1],
                         light='light.plain', button_1_twice_action='off', button_2_twice_action='on')

    async def press(index, gesture):
        env.hass.states.async_set(buttons[index], datetime.now(UTC).isoformat(), {'event_type': gesture})
        await env.hass.async_block_till_done()

    lamp = env.lamps['plain']
    await press(0, 'multi_press_1')
    assert lamp.calls[-1][0] == 'on'
    await press(0, 'multi_press_2')
    assert lamp.calls[-1][0] == 'off'
    await press(1, 'multi_press_2')
    assert lamp.calls[-1][0] == 'on'
    await press(1, 'multi_press_1')
    assert lamp.calls[-1][0] == 'off'
    before = len(lamp.calls)
    env.hass.states.async_set(buttons[0], 'unavailable')
    await press(0, 'multi_press_1')
    assert len(lamp.calls) == before
    env.hass.states.async_set(buttons[0], datetime.now(UTC).isoformat(), {'event_type': 'long_press'})
    await asyncio.sleep(.15)
    assert len(lamp.calls) > before
    await press(0, 'long_release')
    released = len(lamp.calls)
    await asyncio.sleep(.6)
    assert len(lamp.calls) == released


# ---------------------------------------------------------------- ZHA light groups switched on from off

async def plain_off(env, name):
    """Switch-off without a transition, as the dashboard or a voice assistant sends it."""
    await env.hass.services.async_call('light', 'turn_off', {'entity_id': f'light.{name}'}, blocking=True)
    env.lamps[name].calls.clear()


async def test_zha_group_after_plain_off_comes_back_at_its_level_with_the_fade(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.zgroup')
    await plain_off(env, 'zgroup')
    await env.press('button_2_press', settle=None)
    # Without the saved level, ZHA would send the transition alone and the group full brightness.
    assert env.lamps['zgroup'].calls == [('on', {'transition': 1, 'brightness': 64})]
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_zha_group_after_fading_off_comes_back_at_its_level(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.zgroup')
    await env.press('button_2_press', settle=None, spacing=.15)
    assert env.lamps['zgroup'].calls[-1] == ('off', {'transition': 1})
    await env.press('button_2_press', settle=None)
    assert env.lamps['zgroup'].calls[-1] == ('on', {'transition': 1, 'brightness': 64})
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_zha_group_without_saved_level_is_switched_on_without_fade(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.zgroup')
    env.lamps['zgroup'].switched_off_elsewhere()
    await env.hass.async_block_till_done()
    await env.press('button_2_press', settle=None)
    # The On command lets each bulb resume its own level.
    assert env.lamps['zgroup'].calls == [('on', {})]
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_lowest_saved_level_switches_the_lamp_on(env):
    """In Zigbee, a move to level 1 with On/Off means « off » for many lamps."""
    await env.automation('ikea_on_off_switch.yaml', remote=REMOTE, light='light.zgroup')
    await env.hass.services.async_call('light', 'turn_on', {'entity_id': 'light.zgroup', 'brightness': 1}, blocking=True)
    await plain_off(env, 'zgroup')
    assert env.state('zgroup').attributes['off_brightness'] == 1
    env.lamps['zgroup'].calls.clear()
    await env.press('on', settle=.5)
    assert [call[1].get('brightness') for call in env.lamps['zgroup'].calls if call[0] == 'on'] == [2]


async def test_turn_on_action_uses_the_saved_level_of_a_zha_group(env):
    await env.automation('ikea_on_off_switch.yaml', remote=REMOTE, light='light.zgroup')
    await plain_off(env, 'zgroup')
    await env.press('on', cluster_id=6, endpoint_id=1, settle=None)
    assert env.lamps['zgroup'].calls == [('on', {'transition': 1, 'brightness': 64})]
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_turn_on_action_keeps_the_fade_alone_on_a_lamp_that_is_already_on(env):
    await env.automation('ikea_on_off_switch.yaml', remote=REMOTE, light='light.zgroup')
    await env.press('on', cluster_id=6, endpoint_id=1, settle=None)
    assert env.lamps['zgroup'].calls == [('on', {'transition': 1})]
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_preset_on_off_zha_group_uses_its_saved_level(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.zgroup',
                         palette=['blue', 'lime'])
    await plain_off(env, 'zgroup')
    await env.press('press', args=[256, 13, 0], settle=None)
    calls = env.lamps['zgroup'].calls
    assert len(calls) == 1 and calls[0][1]['brightness'] == 64 and calls[0][1]['transition'] == 0.5
    assert calls[0][1]['xy_color'] == pytest.approx(color_util.color_hs_to_xy(247.559, 49.804), abs=1e-3)
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_preset_on_zha_group_without_saved_level_switches_on_first(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.zgroup',
                         palette=['blue', 'lime'])
    env.lamps['zgroup'].switched_off_elsewhere()
    await env.hass.async_block_till_done()
    await env.press('press', args=[256, 13, 0], settle=None)
    calls = env.lamps['zgroup'].calls
    assert calls[0] == ('on', {})
    assert len(calls) == 2 and 'transition' not in calls[1][1] and 'brightness' not in calls[1][1]
    assert calls[1][1]['xy_color'] == pytest.approx(color_util.color_hs_to_xy(247.559, 49.804), abs=1e-3)
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_recall_on_zha_group_without_saved_level_switches_on_first(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.zgroup',
                         center_press_action='recall')
    env.lamps['zgroup'].switched_off_elsewhere()
    await env.hass.async_block_till_done()
    await env.press('toggle', settle=None)
    calls = env.lamps['zgroup'].calls
    assert calls[0] == ('on', {}) and len(calls) == 2
    assert 'transition' not in calls[1][1] and 'brightness' not in calls[1][1]
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_recall_on_zha_group_with_saved_level_keeps_the_fade(env):
    await env.automation('ikea_5_button_remote.yaml', remote=REMOTE, light='light.zgroup',
                         center_press_action='recall')
    await plain_off(env, 'zgroup')
    await env.press('toggle', settle=None)
    calls = env.lamps['zgroup'].calls
    assert len(calls) == 1 and calls[0][1]['brightness'] == 64 and calls[0][1]['transition'] == 0.5
    assert env.state('zgroup').attributes['brightness'] == 64


async def test_lamp_without_zha_attributes_keeps_the_fade_alone(env):
    await env.automation('hue_tap_dial_remote.yaml', remote=REMOTE, light_1='light.one',
                         light_2='light.plain')
    await plain_off(env, 'plain')
    await env.press('button_2_press', settle=None, spacing=.15)
    assert env.lamps['plain'].calls == [('on', {'transition': 1})]
    await env.press('button_2_press', settle=None)
    assert env.lamps['plain'].calls[-1] == ('off', {'transition': 1})


async def test_single_zha_lamp_without_saved_level_keeps_its_fade(env):
    await env.automation('ikea_on_off_switch.yaml', remote=REMOTE, light='light.zlamp')
    env.lamps['zlamp'].switched_off_elsewhere()
    await env.hass.async_block_till_done()
    await env.press('on', cluster_id=6, endpoint_id=1, settle=None)
    # ZHA sends a single lamp its own level: the fade is kept.
    assert env.lamps['zlamp'].calls == [('on', {'transition': 1})]
    assert env.state('zlamp').attributes['brightness'] == 64


async def test_single_zha_lamp_after_plain_off_gets_its_saved_level(env):
    await env.automation('ikea_on_off_switch.yaml', remote=REMOTE, light='light.zlamp')
    await plain_off(env, 'zlamp')
    await env.press('on', cluster_id=6, endpoint_id=1, settle=None)
    assert env.lamps['zlamp'].calls == [('on', {'transition': 1, 'brightness': 64})]
    assert env.state('zlamp').attributes['brightness'] == 64
