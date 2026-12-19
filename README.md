# Softron OnTheAir Video for Home Assistant

[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Ruff workflow](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hassfest.yml)
[![HACS](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/codeql.yml)
[![Local only](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fsoftron-ontheair-video-ha%2Fmain%2Fcustom_components%2Fsoftron_ontheair_video%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![Quality scale: Bronze](https://img.shields.io/badge/quality%20scale-aligned%20with%20Bronze-cd7f32.svg)](#quality-scale)
[![Tests](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/softron-ontheair-video-ha/actions/workflows/tests.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Videobarista/softron-ontheair-video-ha/badge)](https://scorecard.dev/viewer/?uri=github.com/Videobarista/softron-ontheair-video-ha)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Videobarista/softron-ontheair-video-ha?sort=semver)](https://github.com/Videobarista/softron-ontheair-video-ha/releases)

## Installation

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=softron-ontheair-video-ha&category=integration)

1. In OnTheAir Video: *Settings → General → HTTP Server* → enable **Remote Control**.
2. Click the button above, or in HACS: three dots → *Custom repositories* → this repository's URL, category **Integration**.
3. Install **Softron OnTheAir Video** and restart Home Assistant.
4. Your playout Mac may show up under Settings → Devices & Services as discovered; otherwise add it by hand with its IP address and port.

<sub>Requires Home Assistant 2025.8 or newer and OnTheAir Video 4 (not OnTheAir Video Express: it has no REST API). Multi-channel setups: add one entry per instance, port 8081 for the first, 8082 for the second, and so on. Manual install: copy `custom_components/softron_ontheair_video` to `config/custom_components/` and restart.</sub>

## What it does

**Your playout channel, on your Home Assistant dashboard.** See what is on air,
how long the clip still runs and what comes next — and play, pause, stop or skip
from a dashboard, a phone, a wall tablet or an automation.

- ⏱️ **A countdown that just works**: *Clip ends* is a timestamp, so every card shows a live "in 2 minutes" without Home Assistant writing to its database every second
- 🔴 **Tally**: an *On air* sensor that is on while a clip plays — perfect for a studio light, a smart bulb or a red dashboard tile
- 📺 **Output preview**: a camera entity with what is going out, the same picture as Softron's own remote preview page
- 🎬 **Skip to the next live** with one button, for shows that switch between playlists and live sources
- ⚡ **Instant**: push updates over OnTheAir Video's WebSocket, with polling as a safety net
- 💤 **Calm when it is off**: OnTheAir Video quit, or the Mac asleep? The player simply shows *off* and picks up again as soon as the software runs
- 🔍 **Finds it for you**: discovery on the local network, verified before you ever see it

## What you get

| Entity | What it shows |
|---|---|
| **Media player** | Playing / paused / idle / off, the clip on air, its playlist, position and duration, the output as artwork; play, pause, stop, next and previous |
| **On air** | On while a clip plays out |
| **Output preview** (camera) | Still frames of the video output, fetched only while you look |
| **Current clip**, **Playlist**, **Next clip**, **Playback status** | Text sensors |
| **Clip ends** | Timestamp: renders as a live countdown |
| **Clip duration** | Seconds, with the `HH:MM:SS` timecode as an attribute |
| **Skip to next live** | Button |
| *Next live*, *Next live starts* | Disabled by default: the next live item and when it starts |
| *Elapsed*, *Remaining* | Disabled by default: they change every second (see [Keeping the database small](#keeping-the-database-small)) |
| *Enable / Disable time markers* | Disabled by default: clocked items on or off on all playlists (OnTheAir Video 4.5.7 and newer) |
| **Update mode**, **Address**, *Frame rate* | Diagnostics |

## Dashboard ideas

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
      - sensor.ontheair_video_next_clip
      - sensor.ontheair_video_playlist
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

## Options

- **Polling interval** — how often the status is fetched when push is not available (default 2 s; 30 s heartbeat while push works)
- **Use push updates** — the WebSocket; switch off if your network blocks it
- **Fallback frame rate** — only for timecode with frames
- **Output preview** — the artwork and the camera; switch off to fetch no images at all

## Tested on

The REST endpoints and field names follow Softron's API documentation, the
OnTheAir Video 4.2–4.5.7 release notes and Softron's own sample web pages
(`/playback/playing`, `item_display_name`, `item_remaining`, `/playlists`,
`/playback/thumbnail`). Field names are matched against a list of known
aliases, so renamed fields in other versions keep working. The test suite runs
against Home Assistant 2026.2 and 2026.10, hassfest of 2026.12 passes, and the
integration was run end to end on Home Assistant 2026.12 against a stand-in
OnTheAir Video server (push, commands, preview, quitting and restarting).

<sub>If a value stays empty on your version, download the diagnostics of the
device (paths, URLs and credentials are removed from it) and open an issue.</sub>

## Keeping the database small

Playout clocks change every frame. This integration keeps that out of the
recorder: the media player's position is only re-anchored on a seek, pause or
new clip (the frontend moves the progress bar by itself), *Clip ends* is a
stable timestamp, and the per-second *Elapsed* and *Remaining* sensors are
disabled by default. If you enable them, consider excluding them:

```yaml
recorder:
  exclude:
    entity_globs:
      - "sensor.ontheair_video_elapsed"
      - "sensor.ontheair_video_remaining"
```

<details>
<summary><b>How it works</b></summary>

- **Push first, polling as a safety net.** The integration listens on OnTheAir Video's WebSocket (`/playback`, protocol `playback_update_v1`). While messages arrive, polling drops to a 30 s heartbeat; when push goes quiet or is not offered, polling takes over at full speed. Clock-only messages are bundled to at most one update per second.
- **Off is normal.** OnTheAir Video is software that gets quit and runs on a Mac that sleeps. Setup never fails because of that: the media player shows *off*, the rest is unavailable, and it reconnects on its own.
- **Refused password.** Home Assistant asks for new credentials (re-authentication), the rest of your setup is untouched.
- **New address.** Use *Reconfigure* on the entry to change host, port or HTTPS settings.
- **Commands it refuses** show a short message in the frontend instead of an error in the log.
- **Removal.** Delete the entry under Settings → Devices & Services, then remove the integration in HACS and restart.

</details>

<details>
<summary><b>Security</b></summary>

The OnTheAir Video REST API controls a playout channel. Protect it on the
network: keep the playout Mac in a trusted VLAN, enable authentication in
OnTheAir Video's HTTP Server settings, and never expose port 8081 to the
internet.

What the integration adds on top:
- **Local only, enforced**: addresses outside your local network are refused when you set it up (VPN overlays like Tailscale count as local).
- **No redirects**: a redirect is refused instead of followed, so credentials can never be passed on to another host.
- **Untrusted responses**: every response is read with a size limit (2 MB for data, 8 MB for images, 1 MB per WebSocket message), texts are cleaned and capped, timecode is range-checked, and only real images are used as artwork.
- **Certificates checked**: with HTTPS, certificates are verified unless you explicitly allow a self-signed one.
- **Clean diagnostics**: the address, credentials and every file path or URL (which reveal folder names on the playout Mac) are removed.
- **Signed releases**: every release gets a zip with signed SLSA provenance, built by GitHub Actions. Ruff with the Bandit rules, CodeQL and OpenSSF Scorecard run on every change.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

</details>

<a id="local-only"></a><a id="quality-scale"></a>
<details>
<summary><b>Local only and quality scale</b></summary>

The integration only talks to your OnTheAir Video. `scripts/check_local_only.py` (the **Local only** badge) checks the manifest and code: local IoT class, no cloud, no extra packages, no listeners, HTTP and WebSocket connections only from the client through Home Assistant's own session, no hard-coded addresses. The tests run against a real local server and check that redirects to anywhere else are never followed.

Aligned with the Home Assistant quality scale **Bronze** (a self-assessment; Home Assistant only grades core integrations), see [`quality_scale.yaml`](custom_components/softron_ontheair_video/quality_scale.yaml). One deliberate deviation: setup does not fail while OnTheAir Video is not running, because on a playout Mac that is normal.

</details>

## License

[MIT](LICENSE) © 2026 Videobarista.

<sub>Softron and OnTheAir Video are trademarks of Softron Media Services. This is an independent community integration, not affiliated with or endorsed by Softron. It uses the documented OnTheAir Video REST API; no Softron code is included.</sub>
