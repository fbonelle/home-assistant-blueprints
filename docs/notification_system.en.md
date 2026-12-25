# Notification system

[Français](notification_system.md) · **English**

Five blueprints that make up a complete notification system, with a single entry point for every automation.

| Blueprint | Type | Role |
|---|---|---|
| [Notifications — Channel sender](../blueprints/script/notification_system/channel_sender.yaml) | script, parallel | Sends on one channel (mobile app, ntfy or e-mail) and returns `success` when the send went through. |
| [Notifications — Dispatcher](../blueprints/script/notification_system/dispatcher.yaml) | script, parallel | Entry point: picks channels by level, drops duplicates, handles night time, fallback and speech. |
| [Notifications — Mobile relay](../blueprints/automation/notification_system/mobile_relay.yaml) | automation | Sends Home Assistant persistent notifications, and its repairs if wanted, to the dispatcher. Clears them from the phones when they are dismissed. |
| [Notifications — Monthly test](../blueprints/automation/notification_system/monthly_test.yaml) | automation | Once a month, sends a test message on each channel, checks the speakers and tells what no longer works. |
| [Notifications — Text-to-speech](../blueprints/script/notification_system/text_to_speech.yaml) | script, queued | Speaks the message on labelled speakers, one announcement after another. |

Why five rather than one: a blueprint produces a single script or automation. The channel sender is a separate script because, in Home Assistant, that is the only way to know a send failed and fall back to another channel. Speech is separate because it runs queued, while the dispatcher handles several notifications at once.

## Installation

1. Import the blueprints (the monthly test is optional):
   [Channel sender](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fnotification_system%2Fchannel_sender.yaml) ·
   [Dispatcher](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fnotification_system%2Fdispatcher.yaml) ·
   [Mobile relay](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fnotification_system%2Fmobile_relay.yaml) ·
   [Monthly test](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fnotification_system%2Fmonthly_test.yaml) ·
   [Text-to-speech](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ffbonelle%2Fhome-assistant-blueprints%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fnotification_system%2Ftext_to_speech.yaml).
2. Create two helpers: a **text** helper with a maximum length of 255 for the duplicate memory and, if needed, a **toggle** to mute speech.
3. Label the media players that should speak `tts`.
4. Create the scripts and the automations, preferably in a *package*: the [complete example](../examples/notification_system/package.yaml) holds the helpers and the five instances. Create the channel sender and speech first, then the dispatcher, which points to them, then the relay and the monthly test, which point to the dispatcher.

The dispatcher script ID is what automations call, for example `script.notify_dispatch_global`.

## Sending a notification

```yaml
action: script.notify_dispatch_global
data:
  title: Water leak
  message: Water detected in the cellar.
  level: critical          # info (default), warning, critical, technical
  target: all              # main (default) or all
  entity_id: binary_sensor.cellar_leak
  tts: false               # true forces speech
  data:
    snapshot_file: /config/www/snapshots/cellar.jpg
    click: /lovelace/security
```

`data` also accepts `icon` (ntfy icon), `actions` (buttons), `priority` (ntfy; 5 by default for `critical`, otherwise 3) and `tags` (ntfy), `html` (added to the e-mail body), `notif_id` (notification ID) and `skip_trace` (no persistent notification).

## Behaviour

**Channels by level** (configurable in that section): `info`, `warning` and `critical` go to the mobile app; `technical` goes to ntfy; `critical` is also e-mailed. An unknown level is handled as `warning` and reported in the log. `warning`, `critical` and `technical` are written to the logbook.

**Waiting.** The dispatcher only waits for the channel that tells whether the message got through: the mobile app, otherwise ntfy, otherwise the e-mail. The other channels of the same message are copies sent in the background: an SMTP server that does not answer never delays the calling automation.

**Critical alerts and ntfy.** The Home Assistant mobile app integration logs a refused push without reporting it to the script, so this channel always looks successful. For a critical alert, adding `critical` to **Levels sent to ntfy** doubles the send instead of relying on a fallback. The **ntfy entity of critical messages** setting of the channel sender then names a separate topic, to which the ntfy app can give its own sound.

**Mobile app.** Every notification also creates a `sys_disp_…` persistent notification in Home Assistant, except when it comes from the relay. The phone tag is the same ID: dismissing the notification in Home Assistant clears it from the phone. An ID supplied without the prefix gets `sys_disp_` exactly once. At night, only the levels chosen in **Levels that ring at night** keep their sound (`critical` by default); the others arrive silently on iPhone, fallback messages included. Android does not apply this rule: its sound is set per channel, on the phone. `critical` always rings and breaks through silent mode (iOS, and Android when the channel is allowed to).

**Fallback.** An ntfy entity that has just become unavailable, as at Home Assistant start-up, is waited for at most 120 seconds after it became unavailable (**Wait for an ntfy entity that has just become unavailable** in the channel sender, 0 for no wait). If ntfy fails, including when its entity is missing or stays unavailable, the message goes to the mobile app with “🚨 FALLBACK NTFY: ” before the title, unless the app already receives it. The failure of a channel is logged; the other channels are served.

**Duplicate filter.** An identical message (same level, title and text) is not sent again for 5 minutes, even interleaved with other messages (last 10 messages remembered). The window is fixed: a source that keeps flapping comes back once every 5 minutes. One exception: a persistent notification written again with the same text while it is still on screen, such as a configuration error checked every 5 minutes, is sent again once a day only. An automation that repeats the same check gets the same rule by adding `rewritten: true` and a fixed `notif_id` to `data`. A changed text goes out at once, and so does a notification dismissed then created again. An unreadable memory never blocks a send. A dropped duplicate is logged at INFO level in the `notification_system` logger, not as a warning: it is normal operation. The window starts when the awaited send succeeds (see **Waiting**). If it fails, a new call can retry the message.

**Links.** Without an explicit link (`data.click`), a notification opens the history of the given entity, the logs page for `technical`, otherwise the default page. ntfy gets an app link, the e-mail a web link.

**Attachments.** `data.snapshot_file` accepts a local path (`/config/www/…`, `/local/…`, `www/…`), a URL or a media source URI. Each channel receives the form it needs: a URL for ntfy and the mobile app, a media source attachment for the e-mail. A remote image is referenced in the e-mail, since SMTP cannot attach a URL.

**Speech.** `critical` is always spoken; `warning` is spoken during the day when someone is home (`zone.home`); `tts: true` forces speech. The mute switch silences every level except those of **Levels read even when muted** (`critical` by default). Announcements play one after another. For `critical`, Sonos speakers supporting AudioClip use the configured clip volume. Other speakers use their current volume. With no labelled speaker available, nothing is spoken and a warning says so.

**Relay.** The level comes from the title (**Level deduced from the title** section): 🚨, “Emergency” or “Failure” → `critical`; ⚠️, “Alert” and the two security titles of Home Assistant (“Login attempt failed” for a refused sign-in, “Banning IP address” for a banned address) → `warning`; 🔧, 📡, 🔴 or 🟢 → `technical`; otherwise `info`. Dispatcher notifications (`sys_disp_`) are never relayed, which prevents loops. Two prefix lists complete this: **Prefixes never forwarded** (the notification stays in Home Assistant; for example `battery_watch_list_` for the list of [Battery watch](battery_watch.en.md)) and **Prefixes dismissed automatically** (it disappears as soon as it appears and never reaches the phone). Titles written in another language need adapted markers.

**Clearing.** **Notification action used for clearing** accepts a group of phones, such as the family one: an alert dismissed in Home Assistant then disappears from all of them. Every member of the group must be a phone, another channel would send the order as a message.

**Repairs** (**Repairs** section). Home Assistant announces its repairs (integration to sign in to again, removed feature, restart required…) in its settings only. With a title in **Title of the repairs message**, each new repair sends the list of those left to handle; the message opens the repairs page and is cleared once none is left, whether solved or ignored. At start-up, only those just created, for example by an update, are reported. The same list is sent once a day at most. Its level comes from the title, as for other notifications.

**Texts.** The **Texts shown on the phone** section of the dispatcher translates the subtitles shown on iPhone and the start of the title when ntfy has failed. **Title of a notification that has none** does the same in the relay.

**E-mail.** The title and the text are shown as written, even when they contain `<`, `>` or `&`. For a layout, pass HTML in `data.html`.

**Monthly test** (**Monthly test** blueprint). On the first Wednesday of the month at noon by default, each phone, ntfy topic and e-mail address chosen receives a test message. For a phone, choose its entity (`notify.my_phone`) and not the `notify.mobile_app_…` action: only the entity reports a refused send. The speakers and the speech engine are checked without reading anything aloud. The result goes through the dispatcher, which tests it as well: `info` when everything works, otherwise `warning` with the list of failing channels. A test missed because Home Assistant was stopped runs the following week.

## Limits

- Two truly simultaneous dispatcher calls can read the duplicate memory before either writes: Home Assistant offers no atomic conditional write. The relay, being queued, serialises the most frequent path.
- The relay only sees notifications created after it is loaded: Home Assistant does not pass existing ones to automations. Persistent notifications do not survive a restart, and integrations recreate theirs afterwards.
- Home Assistant templates have no access to the translated title of a repair: the message gives the integration and the identifier of the repair, made readable.
- The monthly test proves that Home Assistant handed the message to the sending service, not that it was shown: the phone can still hide it (notifications off, focus mode). A phone connected through local push counts as reached as soon as the message is handed to it.
- The estimated reading time spaces critical announcements. Speaker volume is never changed persistently.

## Tests

`tests/test_notification_system.py` creates the three scripts and the two automations from the published blueprints on Home Assistant (tested and minimum releases, see the [README](../README.en.md#development)), with real helpers, persistent notifications, labels and registries. Only outbound services (mobile app, ntfy, SMTP, speech, volume, scenes, logbook) are doubles, and they can be made to fail. Covered: every level, night time, family target, breaking silence, e-mail and its attachments, ntfy fallback and waiting for ntfy at start-up, the critical ntfy topic, an e-mail that fails or never answers without delaying the caller, an unknown level, duplicates and level escalation, a corrupt memory, IDs, speech (presence, night, mute, missing speakers, clip volume) and the relay (levels, refused sign-in, 1:1 and group clearing, no loop, prefixes, startup, repairs that are new, in a burst, solved, ignored or created at start-up), translated texts, an e-mail with special characters, ntfy without a link, and the monthly test (everything works, refused channel, missing or unavailable entity, speaker switched off, calendar and catch-up).
