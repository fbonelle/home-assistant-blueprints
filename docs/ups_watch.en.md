# UPS watch

[Français](ups_watch.md) · **English** · [Home](../README.en.md)

Version **2026.12.0.0**. A standalone blueprint that watches a UPS monitored by the NUT integration: switch to battery, short battery use, return of mains power, low battery, battery to replace and loss of contact. Every event has its own notification level, which can be changed.

## Installation

1. Use Home Assistant **2026.9 or later**, with the **Network UPS Tools (NUT)** integration configured for the UPS.
2. [Import the blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fups_watch%2Fups_watch.yaml).
3. Create one automation per UPS from the blueprint, select its **Status code** sensor, then fill in the **Notification actions**.

No helper, configuration file or restart is needed. The [examples](../examples/ups_watch/automations.yaml) describe a UPS connected to Home Assistant and a UPS monitored by a NAS; their identifiers are fictitious.

## Two detection sources

The NUT integration reads the UPS **once a minute**. A shorter power cut can therefore go unnoticed in the **Status code** sensor.

- **UPS connected to Home Assistant**, served by the **Network UPS Tools** app: enter the name of the UPS in the app (**UPS name in the local Network UPS Tools app**, the *name* field of its *devices* section). The app sends the `nut.ups_event` event as soon as the UPS changes state; the blueprint uses it for the switch to battery, the return of mains power and the low battery.
- **UPS monitored by another NUT server** (a NAS, for example): leave this field empty. The **Status code** sensor is then the only source. With **Report a battery use seen only through charging**, a UPS that starts charging without having been seen on battery is reported as a short battery use.

For the **Network UPS Tools** app, reading the UPS every two seconds (`pollinterval = "2"` in the configuration of the device) detects short power cuts more reliably than the value of 15 seconds often used.

## Reported events

| Event | Detection | Default level |
|---|---|---|
| Switch to battery (`on_battery`) | `ONBATT` event, or `OB` in the status code, with no return of mains power before the delay **Duration below which a battery use counts as short** | `critical` |
| Short battery use (`short_use`) | Return of mains power before this delay, or charging with no switch to battery seen | `warning` |
| Back on mains power (`back_on_mains`) | `ONLINE` event, or end of `OB`, after a reported switch to battery; the message gives the duration | `info` |
| Low battery (`low_battery`) | `LOWBATT` event, or `LB` in the status code | `critical` |
| Battery to replace (`replace_battery`) | `RB` in the status code, reported once each time it appears | `warning` |
| Alarm (`alarm`) | New value of the **Alarms sensor**, with its text | the one of the battery to replace |
| UPS unreachable (`unreachable`) | **Status code** sensor unavailable during the **Delay before the UPS counts as unreachable** | `warning` |
| UPS reachable again (`reachable_again`) | Return of the sensor, only after a « UPS unreachable » alert | `info` |

The messages quote the charge and the runtime when the optional **Battery charge sensor** and **Battery runtime sensor** are set.

## Settings

| Setting | Default value | Role |
|---|---|---|
| Status code sensor | — | « Status code » sensor of the UPS. |
| Name in notifications | device name | Name shown in the messages. |
| UPS name in the local Network UPS Tools app (optional) | empty | Enables the app events (see above). |
| Battery charge sensor (optional) · Battery runtime sensor (optional) | empty | Quoted in the messages. |
| Alarms sensor (optional) | empty | Reports every new alarm of the UPS. |
| Duration below which a battery use counts as short (seconds) | 10 | A faster return of mains power gives a single short-use message; 0 reports every switch to battery at once. |
| Report a battery use seen only through charging | enabled | Only without the app events. |
| Delay before the UPS counts as unreachable (seconds) | 300 | Unavailability before the restart or the alert. |
| App to restart when the UPS is unreachable (optional) | empty | App restarted once per loss of contact; the alert is sent only if the UPS is still unreachable the same delay after the restart. Needs Home Assistant OS or Supervised. |
| Notification levels | see the table of events | `critical`, `warning`, `info`, `technical`, or `none` to send nothing. |
| Notification actions | persistent notification | Actions run for every event whose level is not `none`. |
| Extra conditions for the notifications | none | Hold the notifications, not the restart of the app. |
| Log the events | disabled | `ups_watch` logger, INFO level. |

## Variables available in the actions

| Variable | Content |
|---|---|
| `ups_title` | Ready-made title, for example `🔋 Living room UPS: on battery`. |
| `ups_message` | Detailed message: charge, runtime, duration. |
| `ups_level` | Level set for the event: `critical`, `warning`, `info` or `technical`. |
| `ups_event` | Identifier of the event, quoted in brackets in the table of events. |
| `ups_name` | Name of the UPS. |

The default levels match those of the dispatcher of the [Notification system](notification_system.en.md):

```yaml
notification_actions:
  - action: script.notify_dispatch_global
    data:
      title: "{{ ups_title }}"
      message: "{{ ups_message }}"
      level: "{{ ups_level }}"
```

## Incorrect configuration

A missing **Status code** sensor, a deleted optional sensor, a delay out of bounds or an app to restart without Home Assistant OS or Supervised block the automation. The problem is shown in a persistent notification and written to the `ups_watch` logger.

## Limits

- The blueprint reads what the UPS reports. A UPS that does not switch to battery (worn battery, device plugged into a surge-only outlet) sends no event: only a test on site reveals it.
- Without the app events, a power cut shorter than one reading of the integration is only seen through the charge that follows, and only if the UPS reports it (`CHRG`).
- The return of mains power and the return of contact are awaited for 24 hours at most.
- A UPS already unreachable when Home Assistant starts is reported after the configured delay; if it becomes reachable in the meantime, nothing is sent.

[Changelog](../CHANGELOG.en.md) · [Origin and license](../NOTICE.en.md)
