# Changelog

[Français](CHANGELOG.md) · **English**

## Device watch 2026.12.4.0 — 2026-12-31

- New **Device watch** blueprint: every device that no longer responds is reported once, with its model and its integration, then when it is back.
- Devices that are switched off every day are excluded by integration (televisions, speakers, phones), and so are services and the clients of routers.
- A whole integration that falls makes a single line, or none when another automation already watches it.

## Lighting 2026.12.4.1 — 2026-12-28

- Removed the internal `max_exceeded` setting, which has no effect with the `restart` mode and was reported by the Spook integration in the Home Assistant repairs. The behavior does not change.

## Home Assistant 2026.12.4 — 28 December 2026

- The whole test suite passes with Home Assistant 2026.12.4: new blueprint versions.
- Battery watch: 2026.12.4.0 (previously 2026.12.3.2).
- Integration watchdog: 2026.12.4.0 (previously 2026.12.3.0).
- Lighting remotes and automatic switch-off: 2026.12.4.0 (previously 2026.12.3.1).
- Notification system: 2026.12.4.0 (previously 2026.12.3.4).
- UPS watch: 2026.12.4.0 (previously 2026.12.3.2).

## Notification system 2026.12.3.4 — 2026-12-25

- New **Monthly test** blueprint: once a month, a test message goes to each phone, ntfy topic and e-mail address chosen, the speakers are checked, and the result names what no longer works.
- Dispatcher and relay: the texts shown on the phones (iPhone subtitles, title of a fallback message, title of a notification that has none) can be translated in the settings.
- E-mail: a title or a text containing `<`, `>` or `&` is shown as written instead of breaking the layout.
- ntfy: a message sent without a link or an icon is no longer refused.

## Notification system 2026.12.3.3 — 2026-12-25

- Relay: the new repairs of Home Assistant (integration to sign in to again, removed feature, restart required…) can be sent to the phone, in a single message that lists what is left to do and is cleared once everything is handled. New **Title of the repairs message** setting, empty by default.
- Relay: a refused sign-in and a banned address arrive as `warning` instead of `info`. A customised list of markers needs “Login attempt failed” and “Banning IP address” added.
- Relay: clearing can target a group of phones.
- Dispatcher: `rewritten` and `notif_id` are documented for automations that repeat the same check.

## Notification system 2026.12.3.2 — 2026-12-25

- Critical alert: it is read aloud even when text-to-speech is muted. The new **Levels read even when muted** setting chooses these levels.
- Critical alert: it can also go to a separate ntfy topic (**ntfy entity of critical messages**), at the highest priority, by adding `critical` to **Levels sent to ntfy**. A push refused by the mobile app service is not reported to the script: two channels are better than a fallback.
- An SMTP server that does not answer no longer delays the calling automation: the dispatcher waits for one channel only, the copies leave in the background.
- An unknown level, for example `error`, is handled as `warning` and reported in the log, instead of arriving as `info` with no trace.
- An ntfy failure no longer sends again a message the mobile app has already received.

## Lighting 2026.12.3.1 — Battery watch 2026.12.3.2 — UPS watch 2026.12.3.2 — 2026-12-25

- Lighting: a ZHA lamp or group switched off at level 1 comes back at level 2. In Zigbee, level 1 switches many lamps off.
- Lighting: *Cooler white* and *Warmer white*, pressed or held, move step by step on a color lamp without an adjustable white. The white on display is deduced from its color; until now, the same command was repeated.
- Battery watch: a device with a battery level and a « low battery » alert counts as one line and one alert. Duplicate items already in the list are merged.
- Battery watch: with an optional Text helper (**Text helper that keeps the start of the silences**), a restart of Home Assistant no longer resets the delay of silent devices.
- Battery watch and UPS watch: the log option really writes to the log, with no configuration of the logger integration.

## UPS watch 2026.12.3.1 — 2026-12-25

- **New required setting**: one Text helper per UPS (**Text helper that keeps the state of the UPS**), maximum length 255. It remembers the power state and what has already been reported.
- The return of mains power and the return of contact are no longer lost when they happen while the alert is being sent, during a restart of Home Assistant or after more than 24 hours. Their duration is the real one.
- A power cut in progress when Home Assistant starts is reported. The status code replaces an event of the Network UPS Tools app that was not received.
- A loss of contact during a power cut no longer repeats the messages, and a battery to replace is no longer reported again after a restart.
- An alarm that replaces another one is reported.
- A failing notification action no longer holds back the next message, and the configuration alert disappears once the settings are corrected.

## Notification system 2026.12.3.1 — Battery watch 2026.12.3.1 — 2026-12-25

- Notifications: at night, messages really arrive without a sound on iPhone. The word `none` was sent in a form the iOS app does not recognise. The new **Levels that ring at night** setting chooses the levels that ring anyway (`critical` by default); `critical` always rings. The ntfy fallback follows the same rule.
- Notifications: a persistent notification written again with the same text while it is still on screen is no longer sent to the phone at every check, but once a day at most.
- Notifications: a message whose fingerprint contains only digits no longer escapes the duplicate filter, the memory adapts to the length of the helper, and dismissing a notification ignored by the relay no longer sends a clearing order to the phone.
- Battery watch: the persistent notification of the list is no longer rewritten for each additional silent hour or lower level. Its ID now starts with `battery_watch_list_`, separate from the one of configuration errors, which disappear as soon as the settings are corrected.

## Home Assistant 2026.12.3 — 20 December 2026

- The whole test suite passes with Home Assistant 2026.12.3: new blueprint versions.
- Battery watch: 2026.12.3.0 (previously 2026.12.2.0).
- Integration watchdog: 2026.12.3.0 (previously 2026.12.2.0).
- Lighting remotes and automatic switch-off: 2026.12.3.0 (previously 2026.12.2.1).
- Notification system: 2026.12.3.0 (previously 2026.12.2.0).
- UPS watch: 2026.12.3.0 (previously 2026.12.2.0).

## Lighting 2026.12.2.1 — 2026-12-15

- A ZHA light group switched on by a remote after a switch-off from the dashboard or a voice assistant no longer comes on at full brightness: the level ZHA saved at the switch-off is sent with the transition. Without a saved level, the lamp is switched on without a transition and resumes its own level.

## Home Assistant 2026.12.2 — 10 December 2026

- The whole test suite passes with Home Assistant 2026.12.2: new blueprint versions.
- Battery watch: 2026.12.2.0 (previously 2026.12.1.0).
- Integration watchdog: 2026.12.2.0 (previously 2026.12.1.0).
- Lighting remotes and automatic switch-off: 2026.12.2.0 (previously 2026.12.1.0).
- Notification system: 2026.12.2.0 (previously 2026.12.1.0).
- UPS watch: 2026.12.2.0 (previously 2026.12.1.0).

## Home Assistant 2026.12.1 — 8 December 2026

- The whole test suite passes with Home Assistant 2026.12.1: new blueprint versions.
- Battery watch: 2026.12.1.0 (previously 2026.12.0.0).
- Integration watchdog: 2026.12.1.0 (previously 2026.12.0.0).
- Lighting remotes and automatic switch-off: 2026.12.1.0 (previously 2026.12.0.1).
- Notification system: 2026.12.1.0 (previously 2026.12.0.0).
- UPS watch: 2026.12.1.0 (previously 2026.12.0.0).

## UPS watch 2026.12.0.0 — 2026-12-06

- New blueprint: watch of a NUT UPS (switch to battery, short battery use, return of mains power, low battery or battery to replace, alarms, loss of contact with an optional restart of the app), with one notification level per event.

## Lighting 2026.12.0.1 — 2026-12-03

- Add support for the IKEA BILRESA dual button remote over Matter.

## Home Assistant 2026.12.0 — 3 December 2026

- The whole test suite passes with Home Assistant 2026.12.0: new blueprint versions.
- Battery watch: 2026.12.0.0 (previously 2026.11.3.1).
- Integration watchdog: 2026.12.0.0 (previously 2026.11.3.1).
- Lighting remotes and automatic switch-off: 2026.12.0.0 (previously 2026.11.3.1).
- Notification system: 2026.12.0.0 (previously 2026.11.3.1).

## 2026.11.3.1 — 2026-11-25

- Sliding compatibility window: minimum release is the validated Home Assistant month minus three calendar months; prerequisites and tests stay synchronized automatically.
- Validate this minimum before every automatic publication.
- All families move to **2026.11.3.1**.
- The dispatcher records deliveries accepted by a channel and also works when Logbook is disabled.
- Battery Watch retries failed immediate alerts on the next scan.
- Critical speech uses clip volume on supported Sonos speakers and the current volume on other speakers.

## Home Assistant 2026.11.3 — 25 November 2026

- The whole test suite passes with Home Assistant 2026.11.3: new blueprint versions.
- Battery watch: 2026.11.3.0 (previously 2026.11.2.0).
- Integration watchdog: 2026.11.3.0 (previously 2026.11.2.0).
- Lighting remotes and automatic switch-off: 2026.11.3.0 (previously 2026.11.2.0).
- Notification system: 2026.11.3.0 (previously 2026.11.2.0).

## Home Assistant 2026.11.2 — 23 November 2026

First published version, validated with Home Assistant 2026.11.2.

- Battery watch: 2026.11.2.0.
- Integration watchdog: 2026.11.2.0.
- Lighting remotes and automatic switch-off: 2026.11.2.0.
- Notification system: 2026.11.2.0.
