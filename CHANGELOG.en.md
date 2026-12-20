# Changelog

[Français](CHANGELOG.md) · **English**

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
