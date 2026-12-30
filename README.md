# Softron OnTheAir Video for Home Assistant

⭐ **Using or liking this integration? Give it a star on [GitHub](https://github.com/Videobarista/softron-ontheair-video-ha)**, it helps others find it.

[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Ruff workflow](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hassfest.yml)
[![HACS](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/codeql.yml)
[![Tests](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/tests.yml)
[![Quality scale: Gold (aligned)](https://img.shields.io/badge/quality%20scale-Gold%20(aligned)-ffd700.svg)](#quality-scale)
[![Local only](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fsoftron-ontheair-video-ha%2Fmain%2Fcustom_components%2Fsoftron_ontheair_video%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Videobarista/softron-ontheair-video-ha/badge)](https://scorecard.dev/viewer/?uri=github.com/Videobarista/softron-ontheair-video-ha)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Videobarista/softron-ontheair-video-ha?sort=semver)](https://github.com/Videobarista/softron-ontheair-video-ha/releases)
[![GitHub stars](https://img.shields.io/github/stars/Videobarista/softron-ontheair-video-ha?style=flat)](https://github.com/Videobarista/softron-ontheair-video-ha/stargazers)

<!-- ha-marketplace:exclude-start -->
[![Open this repository in the Home Assistant Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=softron-ontheair-video-ha&category=integration)
<!-- ha-marketplace:exclude-end -->

Home Assistant custom integration for **Softron OnTheAir Video**, the playout
software for the Mac. It talks to OnTheAir Video's own REST API and WebSocket
on your local network and turns the playout channel into a media player with
sensors, buttons and an output preview.

**Your playout channel, on your Home Assistant dashboard.** See what is on air,
how long the clip still runs and what comes next — and play, pause, stop or skip
from a dashboard, a phone, a wall tablet or an automation.

- ⏱️ **A countdown that just works**: *Clip ends* is a timestamp, so every card shows a live "in 2 minutes" without Home Assistant writing to its database every second
- 🔴 **Tally**: an *On air* sensor that is on while a clip plays — perfect for a studio light, a smart bulb or a red dashboard tile
- 📺 **Output preview**: a camera entity with what is going out, the same picture as Softron's own remote preview page
- 🎬 **Skip to the next live** with one button, for shows that switch between playlists and live sources
- ⚡ **Instant**: push updates over OnTheAir Video's WebSocket, with polling as a safety net
- 💤 **Calm when it is off**: OnTheAir Video quit, or the Mac asleep? The player simply shows *off* and picks up again as soon as the software runs
- 🔁 **Playlist at a glance**: loop, chain and cue mode of the playlist on air, and a **Cue** button that puts the first frame ready
- 💬 **Feedback where you look**: when OnTheAir Video refuses something, the reason shows in *Last message* on your dashboard — like in its own web interface, and not in the Home Assistant log
- 🔍 **Finds it for you**: OnTheAir Video announces itself on the network, shows up under Devices & services, and is followed when the Mac gets a new IP address

## Supported devices

| Software | Status |
| --- | --- |
| OnTheAir Video 4 (4.5 and newer) | Developed and tested against OnTheAir Video 4.5.7, including the free demo version from Softron's website. |
| OnTheAir Video 4.0 to 4.4 | Should work: the REST API is the same. *Time markers* needs 4.5.7 or newer. Not tested. |
| Several instances on one Mac | One entry per instance: port 8081 for the first, 8082 for the second, and so on. |
| OnTheAir Video Express | Not supported: it has no REST API. |

## Installation

Requires Home Assistant 2025.8 or newer.

1. In OnTheAir Video: *Settings → General → HTTP Server* → enable **Remote Control**.
<!-- ha-marketplace:exclude-start -->
2. In Home Assistant: *Settings → Marketplace* → **Add from link** → paste this repository's URL. Or use the button at the top of this page.
3. Install **Softron OnTheAir Video** and restart Home Assistant when the Marketplace asks for it.
<!-- ha-marketplace:exclude-end -->
4. Your playout Mac shows up under *Settings → Devices & services* as **Discovered** (see [Discovery](#discovery)); otherwise add it by hand: *Add integration* → *Softron OnTheAir Video*.

<!-- ha-marketplace:exclude-start -->
<sub>Manual install: copy `custom_components/softron_ontheair_video` to `config/custom_components/` and restart.</sub>
<!-- ha-marketplace:exclude-end -->

## Configuration

### Setup form

| Field | What to enter |
| --- | --- |
| Host | The IP address or host name of the Mac running OnTheAir Video. No `http://` and no path; a pasted URL is cleaned up. Only local network addresses are accepted. |
| Port | 8081 for the first instance, 8082 for the second, and so on. |
| Name | The name of the device in Home Assistant (default *OnTheAir Video*). |
| Username, Password | Only when *Require Authentication* is on in OnTheAir Video's HTTP Server settings. The user needs the level *Modify And Control Playlists* to control playback. Without authentication the password is never sent. |
| Use HTTPS | Only when a TLS certificate is installed in OnTheAir Video. |
| Verify SSL certificate | Turn off for a self-signed certificate. |

A discovered instance only asks for the username and password; `user1`, the
user OnTheAir Video creates by default, is filled in.

### Options

*Settings → Devices & services → Softron OnTheAir Video → Configure*:

| Option | Default | Range | What it does |
| --- | --- | --- | --- |
| Polling interval | 2 s | 1–60 s | How often the status is fetched while push is not available. While push works, polling drops to a 30 s heartbeat. |
| Use push updates | on | | The WebSocket. Switch off if your network blocks it. |
| Fallback frame rate | 25 | 1–120 fps | Only to convert timecode with frames when OnTheAir Video does not report a frame rate. |
| Output preview | on | | The artwork and the camera. Switch off to fetch no images at all. |

## Discovery

OnTheAir Video announces itself over Bonjour (`_ontheairvideo_http._tcp`)
under its *Server Name*. Home Assistant checks the address with `GET /info`,
without credentials, before it shows a discovery card, so other devices never
reach you.

**A new IP address is followed.** OnTheAir Video has no serial number, so the
integration recognises an instance by its Bonjour server name or by its
computer name, on the same port. When the Mac comes back with another address
and its old one no longer answers, the entry moves to the new address by itself.
If two entries would fit, nothing is guessed: the discovery card is shown.
*Reconfigure* on the entry changes host, port or HTTPS settings by hand.

## Supported functions

| Entity | What it shows |
|---|---|
| **Media player** | Playing / paused / idle / off, the clip on air, its playlist, position and duration, the output as artwork; play (resumes a paused clip), pause, stop, next and previous |
| **On air** | On while a clip plays out |
| **Locked** | On while OnTheAir Video's interface is locked |
| **Loop**, **Chain**, **Cue mode** | The settings of the playlist on air (or the front playlist when nothing plays); *Shuffle* is disabled by default |
| **Cue** | Button: puts the first frame ready without playing (nothing on air: the front playlist; paused: the clip back to its first frame). *Play* then really starts it. Never interrupts a clip that is on air |
| **Skip to next live** | Button: leaves a live item |
| **Last message** | `OK`, or what OnTheAir Video answered when it refused a command ("No playlist opened", "Nothing is playing", ...); back to `OK` as soon as a command is accepted. Also fired as the event `softron_ontheair_video_message` |
| *Time markers* (switch) | Disabled by default: the clock icon of OnTheAir Video's playlists — clips with a start time start by themselves; switches all playlists (OnTheAir Video 4.5.7 and newer) |
| *Space bar* | Disabled by default: the space bar of the playout Mac (in a cue-mode playlist it starts the cued clip) |
| **Output preview** (camera) | Still frames of the video output, fetched only while you look |
| **Current clip**, **Next clip**, **Playlist**, **Playback status** | Text sensors; the next clip is read from the playlist (comments and disabled clips skipped, "Play next" respected) |
| **Clip ends**, **Playlist ends** | Timestamps: they render as live countdowns |
| **Clip duration** | Seconds, with the `HH:MM:SS` timecode as an attribute |
| *Next live*, *Next live starts* | Disabled by default: the next live item and when it starts |
| *Timecode*, *Elapsed*, *Remaining* | Disabled by default: the running clock of the clip (`HH:MM:SS:FF`, seconds); see [Keeping the database small](#keeping-the-database-small) |
| **Video output** | The output device and format of the playlist, eg. `Virtual Output (1080i 59.94)` |
| **Update mode**, **Address**, *Frame rate* | Diagnostics |

The device shows the OnTheAir Video version and build; its *Visit* link opens OnTheAir Video's own web interface (`/web_ui/index.html`).

The device shows the OnTheAir Video version and build; its *Visit* link opens OnTheAir Video's own web interface (`/web_ui/index.html`).

## How data is updated

- **Push first, polling as a safety net.** The integration listens on OnTheAir Video's WebSocket (`/playback`, protocol `playback_update_v1`). While messages stream in they are the truth and polling drops to a 30 s heartbeat that fills in what push does not carry (playlist name, playlist end, next live). When push goes quiet, polling takes over at the configured interval. Right after a command the next poll shows its effect at once.
- **Playlist properties.** Loop, chain, shuffle and the video output are checked every 5 seconds with one small request, also while push streams. A change of loop or shuffle changes *Next clip* straight away; clips added or removed make the integration read the clip list again, and it is refreshed once a minute while a clip plays.
- **Front playlist.** With nothing on air the integration shows the settings of the front playlist, or of the playlist that was on air last.
- **Off is normal.** OnTheAir Video is software that gets quit, on a Mac that sleeps. Setup never fails because of that: the media player shows *off*, the other entities are unavailable, and it reconnects on its own. This is logged once as info, and once when it is back.
- **Login.** With *Require Authentication* on, the integration logs in with `PUT /authorize` and uses the token it gets; after a restart of OnTheAir Video it logs in again by itself. A refused password starts re-authentication; a user that may not control playback raises a repair under *Settings → System → Repairs*.

### Keeping the database small

Playout clocks change every frame, and OnTheAir Video pushes them about 25
times a second. This integration keeps all of that out of Home Assistant:

- the media player's position is only re-anchored on a seek, pause or new clip (the frontend moves the progress bar by itself);
- *Clip ends* and *Playlist ends* are timestamps that stay put while the clip plays;
- clock-only messages are not passed on at all, unless you enable *Timecode*, *Elapsed* or *Remaining* — then at most once a second.

Result: a playing clip writes **no** state changes until something really
changes (a new clip, pause, stop). If you enable a clock sensor, consider
keeping it out of the history:

```yaml
recorder:
  exclude:
    entity_globs:
      - "sensor.ontheair_video_timecode"
      - "sensor.ontheair_video_elapsed"
      - "sensor.ontheair_video_remaining"
```

## Use cases

- **Tally.** A studio light, an on-air sign or a red dashboard tile follows *On air*.
- **Countdown for the floor.** A wall tablet shows the clip on air, *Clip ends* as a live countdown and the next clip.
- **Warnings before the end.** An automation flashes a light or sends a notification a minute before the clip or the playlist ends.
- **One button for the operator.** *Cue* puts the first frame ready, *Play* starts it, from a phone or a Stream Deck that talks to Home Assistant.
- **Messages where people look.** When OnTheAir Video refuses something, the reason shows on the dashboard or as a notification instead of in a log.
- **Room logic.** Dim the lights when the playlist starts, bring them up when it ends.

## Examples

<details>
<summary><b>On-air tile with countdown</b></summary>

```yaml
type: vertical-stack
cards:
  - type: media-control
    entity: media_player.ontheair_video
  - type: tile
    entity: binary_sensor.ontheair_video_on_air
    color: red
  - type: entities
    entities:
      - entity: sensor.ontheair_video_clip_ends
        format: relative
      - entity: sensor.ontheair_video_playlist_ends
        format: relative
      - sensor.ontheair_video_next_clip
      - sensor.ontheair_video_playlist
  - type: glance
    entities:
      - binary_sensor.ontheair_video_loop
      - binary_sensor.ontheair_video_chain
      - binary_sensor.ontheair_video_cue_mode
      - switch.ontheair_video_time_markers
  - type: horizontal-stack
    cards:
      - type: button
        entity: button.ontheair_video_cue
      - type: tile
        entity: sensor.ontheair_video_last_message
  - type: picture-entity
    entity: camera.ontheair_video_output_preview
    show_state: false
```

</details>

<details>
<summary><b>Automation: warn one minute before the clip ends</b></summary>

```yaml
automation:
  - alias: "Playout: one minute left"
    triggers:
      - trigger: template
        value_template: >
          {{ states('sensor.ontheair_video_clip_ends') not in ['unknown', 'unavailable']
             and (as_datetime(states('sensor.ontheair_video_clip_ends')) - now()).total_seconds() < 60 }}
    actions:
      - action: light.turn_on
        target:
          entity_id: light.studio_warning
        data:
          color_name: orange
```

</details>

<details>
<summary><b>Automation: OnTheAir Video's messages as a notification</b></summary>

```yaml
automation:
  - alias: "Playout message"
    triggers:
      - trigger: event
        event_type: softron_ontheair_video_message
    actions:
      - action: persistent_notification.create
        data:
          title: "OnTheAir Video"
          message: "{{ trigger.event.data.command }}: {{ trigger.event.data.message }}"
```

</details>

<details>
<summary><b>Automation: studio light follows tally</b></summary>

```yaml
automation:
  - alias: "Playout tally"
    triggers:
      - trigger: state
        entity_id: binary_sensor.ontheair_video_on_air
    actions:
      - action: "light.turn_{{ 'on' if trigger.to_state.state == 'on' else 'off' }}"
        target:
          entity_id: light.on_air_sign
```

</details>

## Timecode

OnTheAir Video mixes how it reports time. Everything is turned into seconds
before it reaches Home Assistant, with the readable `HH:MM:SS` kept as an
attribute:

| OnTheAir Video sends | Home Assistant gets |
|---|---|
| `47.6` | 47.6 s |
| `"00:00:10"` | 10 s |
| `"01:02:03:12"` (frames) | 3723.48 s at 25 fps |
| `"01:02:03;12"` (drop frame) | same, semicolon accepted |
| `"00:01:02.500"` | 62.5 s |
| `"-00:00:05"` (countdown) | 5 s remaining |

Frames are converted with the frame rate OnTheAir Video reports; when it does
not report one, the fallback from the options is used (25 fps by default).

## Known limitations

- **Read only where the API is.** Loop, chain, cue mode, shuffle, the lock and the video output (format and frame rate) can be read, not changed: OnTheAir Video's API has no call for them. The integration does not use the web interface to get around that.
- **Shuffle.** With shuffle on, OnTheAir Video picks the next clip itself, so *Next clip* stays empty.
- **Play restarts a playlist.** OnTheAir Video's play always starts from the top, so the media player resumes a paused clip instead, and sends nothing while a clip already plays.
- **Commands OnTheAir Video refuses do not raise an error.** "Nothing is playing" or "No playlist opened" is normal operating feedback: it goes to *Last message* and the event, not to the log. Automations that depend on a command should check *Playback status* or *Last message*.
- **At most 10 commands a second** reach OnTheAir Video; more are skipped and reported in *Last message*.
- **OnTheAir Video Express** has no REST API and is not supported.
- **IPv4 only** for discovery; an IPv6 address can be entered by hand.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| The Mac is not discovered | Enable *Remote Control* in OnTheAir Video's HTTP Server settings. Bonjour only crosses VLANs with an mDNS reflector; otherwise add the instance by hand. |
| *Cannot connect* while setting up | Check host and port (8081, 8082, ...) and that OnTheAir Video is running. Open `http://<host>:8081/info` in a browser on the same network: any answer, also *403* when authentication is on, means the address is right. |
| The media player stays *off* | OnTheAir Video is quit, or the Mac sleeps. It comes back by itself; the log has one info line for each change. |
| A repair says the login may not control playback | Give the user *Modify And Control Playlists* or *Full Access* in OnTheAir Video, or pick another user with *Reconfigure*. The repair goes away by itself. |
| *Last message* says "No playlist opened" | Open a playlist in OnTheAir Video; play starts the front playlist. |
| Loop, Chain or Next clip stay unknown | No playlist is open, or the clip list could not be read. Download the diagnostics. |
| Values stay empty on your version | Download the diagnostics of the device (credentials, addresses, computer names, paths and URLs are removed from it) and open an issue. |

For more detail, add this to `configuration.yaml` and restart:

```yaml
logger:
  logs:
    custom_components.softron_ontheair_video: debug
```

## Security

Keep the playout Mac on a trusted network, turn on authentication in OnTheAir Video and never expose port 8081 to the internet. On top of that the integration:
- only accepts local addresses, never follows redirects and sends the password only to `/authorize`, never during discovery;
- treats every answer as untrusted: size limits, cleaned texts, broken or absurd JSON ignored;
- passes at most 10 commands a second, so a looping automation cannot flood the Mac;
- keeps addresses, credentials, computer names and file paths out of logs and diagnostics.

Releases are signed (SLSA); Ruff with the Bandit rules, CodeQL and OpenSSF Scorecard run on every change. To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Local only

The integration only talks to your OnTheAir Video. `scripts/check_local_only.py` (the **Local only** badge) checks the manifest and code: local IoT class, no cloud, no extra packages, no listeners, HTTP and WebSocket connections only from the client through Home Assistant's own session, no hard-coded addresses. Discovery through Home Assistant's own zeroconf is allowed. The tests run against a real local server and check that redirects to anywhere else are never followed.

## Quality scale

**Aligned with the Home Assistant quality scale: Gold.** The integration follows the Bronze, Silver and Gold rules of the Home Assistant integration quality scale. Home Assistant only grades core integrations, so this is a self-assessment, not an official tier, recorded rule by rule in [`quality_scale.yaml`](custom_components/softron_ontheair_video/quality_scale.yaml).

Rules that do not apply are marked exempt there, each with the reason:

- *test-before-setup*: setup deliberately never fails while OnTheAir Video is quit; the connection is tested in the config flow and in reconfigure instead.
- *dynamic-devices* and *stale-devices*: one entry is one OnTheAir Video instance.
- *action-setup* and *docs-actions*: the integration registers no actions of its own.

The Tests workflow fails below 95 % line coverage. The suite covers the config flow, discovery and following a new address, reauthentication, reconfigure, the options, setup with OnTheAir Video running and quit, every platform, the repair, translated errors, diagnostics, and the API client against a real local server (logins, refusals, timeouts, oversized and malformed answers, redirects).

## Removal

Delete the entry under *Settings → Devices & services*, then remove the integration in the Marketplace and restart Home Assistant. Nothing is changed in OnTheAir Video itself.

## License

[MIT](LICENSE) © 2026 Videobarista.

<sub>Softron and OnTheAir Video are trademarks of Softron Media Services. This is an independent community integration, not affiliated with or endorsed by Softron. It uses the documented OnTheAir Video REST API; no Softron code is included.</sub>
