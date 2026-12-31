# Device watch

[Français](device_watch.md) · **English** · [Home](../README.en.md)

Version **2026.12.4.0**. A standalone blueprint that reports once every device that no longer responds, then its return. It leaves out what is switched off or leaves home every day, and a whole integration that falls makes a single line. No shared file or custom component is required.

## Installation

1. Use Home Assistant **2026.9 or later**.
2. [Import the blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fdevice_watch%2Fdevice_watch.yaml).
3. In **Settings → Devices & services → Add integration**, add **Local To-do** and create a dedicated list, for example “Unreachable devices”. Reserve it for this automation.
4. Create an automation from the blueprint, select the list, then fill in **Actions when devices no longer respond** and **Actions when devices respond again** (for example a phone notification or an existing notification script).

The [automation example](../examples/device_watch/automations.yaml) only uses fictitious identifiers. A Local To-do list is created from the UI; it cannot be declared in YAML. Adjust the blueprint path if Home Assistant suggests another name when importing.

## What is reported

A device no longer responds when **all** its entities have been `unavailable` for the configured delay (**Delay before reporting a device**, 30 minutes by default). A single entity that still responds rules it out. The `unknown` state is a normal one, for example for a button that was never used.

| Situation | Message |
|---|---|
| A device | `• Leak sensor — TS0207, Zigbee — since 08:00` |
| A device and those behind it | `• Water timer — WT-02, MQTT — since 08:00 (and 2 behind it)` |
| An integration of which nothing responds any more | `• Netatmo — whole integration, 3 devices — since 08:00` |
| A return | `• Leak sensor — unreachable for 1 h 12 min` |

The line gives the model and the integration, so that two devices with the same name can be told apart. All the devices found by one check leave in a single message.

**Whole integration.** From two silent devices on, when no device of the same integration entry responds any more, the entry is what is reported. The services of that integration (an update, for example) do not count. When it is back, a device that is still missing is reported in turn.

**Second look.** When something changed, the automation looks again two minutes later and only reports what is still true. After a restart or the return of an integration, devices come back one after the other.

## What is left out

- **Excluded integrations**: the integrations whose devices are switched off or leave home every day. By default: `androidtv_remote`, `apple_tv`, `browser_mod`, `cast`, `dlna_dmr`, `icloud`, `icloud3` and `mobile_app`. Any other integration is added by its domain.
- **The clients of a router**: a device behind another one that carries a presence tracker is always ignored.
- **Services**: Home Assistant tells equipment from services (weather, calendar, app, custom repository, monitor). **Also report services** adds them.
- **Excluded devices** and **Excluded labels**: chosen devices, or those carrying a label.

A device already reported, then excluded, disabled or deleted, leaves the list without a message.

## Along with another automation

[Integration watchdog](integration_watchdog.en.md) reloads a failing integration and notifies you when its attempts are not enough. To avoid two alerts, enter these integrations, by their domain, in **Integrations watched by another automation**. When nothing responds there any more, Device watch sends nothing: the outage is only noted in the list, already checked. A device that fails alone, while the others respond, is still reported here.

## The to-do list

The list acts as memory, including across restarts, and has no size limit:

- an outage is reported once, until the device is back;
- its item is removed when the device responds again;
- **checking an item** means that its return will not be announced, and takes it out of the manual run;
- items added by hand are ignored. Only those whose description starts with `device_watch:` are managed; do not edit that description.

A message that fails is sent again at the next check. **Menu → Run actions** sends the complete list of the outages in progress, which lets you test the actions; nothing is sent when everything responds.

## Variables available in the actions

| Variable | Content |
|---|---|
| `device_title` | Ready-to-use title: `🔴 Unreachable devices (2)` or `🟢 Devices back (1)`. |
| `device_message` | One line per device, sorted by name. |
| `device_new` | Outages just detected. |
| `device_all` | Every outage in progress, except the checked ones. |
| `device_count` | Number of outages in progress, except the checked ones. |
| `device_back` | Devices that are back: `name` and `minutes` (length of the outage). |

Each item of `device_new` and `device_all` contains `id` (device identifier, empty for a whole integration), `entry` (integration entry), `name`, `details` (model and integration), `since` (timestamp of the start), `more` (number of devices behind it) and `whole` (true for a whole integration). They let you write the message in another language:

```yaml
alert_actions:
  - action: script.home_notification
    data:
      title: "Unreachable devices"
      message: >-
        {% for d in device_new %}{{ d.name }} ({{ d.details }}), since {{ d.since | timestamp_custom('%H:%M') }}
        {% endfor %}
```

## Invalid configuration

A to-do list that is missing, unavailable or unable to add, update, remove and describe its items, or an out-of-range setting, stops the automation without changing the list. The problem is shown in a persistent notification and written to the `device_watch` log.

## Limits

- Home Assistant forgets at every restart since when a device has been unavailable: the delay then starts again for an outage that was not reported yet.
- A device whose integration keeps the last known state, without turning `unavailable`, is not seen.
- The blueprint does not know why a device is silent: a plug that was switched off and a failure look the same.

[Changelog](../CHANGELOG.en.md) · [Attribution and license](../NOTICE.en.md)
