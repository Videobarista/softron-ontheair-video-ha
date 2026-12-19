# Changelog

## v1.0.1 - 2026-12-19

### Changed
- The manifest now declares its category (Media & entertainment → TV & streaming) and its connectivity (network), as Home Assistant and HACS now expect.
- Dependabot bundles all GitHub Actions updates into one pull request.

## v1.0.0 - 2026-12-19

### Added
- Discovery: OnTheAir Video instances announced on the local network are offered automatically, after a live check that the address really answers like OnTheAir Video.
- Push updates over OnTheAir Video's WebSocket (`/playback`, protocol `playback_update_v1`), with polling as a fallback and a 30 s heartbeat while push works.
- Output preview camera entity (`/playback/thumbnail`).
- *On air* binary sensor, *Clip ends* and *Next live starts* timestamp sensors, *Skip to next live* button, *Enable / Disable time markers* buttons, *Update mode* and *Address* diagnostic sensors.
- Re-authentication flow when OnTheAir Video refuses the credentials, and a reconfigure flow to change host, port or HTTPS settings.
- Translated error messages for refused commands; English and Dutch translations throughout.
- Test suite (pytest-homeassistant-custom-component), including tests against a real local HTTP and WebSocket server; aligned with the Home Assistant quality scale Bronze tier.
- Local-only check script and workflow, Ruff with Bandit rules, CodeQL, OpenSSF Scorecard, signed release zips with SLSA provenance, Dependabot.
- Generic brand icon and logo.

### Changed
- The repository moved to the Videobarista account.
- Reads the clip name and remaining time from `/playback/playing`, the endpoint Softron's own sample pages use (`item_display_name`, `item_remaining`).
- Recorder friendly: the media player position is only re-anchored on a seek, pause or new clip; elapsed and remaining seconds are now disabled by default.
- Setup no longer fails while OnTheAir Video is not running: the media player shows *off* and the entry reconnects in the background.
- Credentials are sent as a standard Authorization header (aiohttp's `BasicAuth` is deprecated).
- Modernised for current Home Assistant: `runtime_data`, typed config entry, options flow with automatic reload, entity and icon translations.

### Fixed
- The output thumbnail never appeared as media player artwork.
- A pasted URL with a port (`http://host:8081/...`) left the port in the host field.

### Security
- Redirects are never followed, so credentials cannot be passed on to another host.
- Size limits on every response and WebSocket message; texts cleaned and capped; timecode range-checked; only real images accepted as artwork.
- Addresses outside the local network are refused during setup.
- HTTPS certificates are verified by default.
- Diagnostics remove the address, credentials and all file paths and URLs.

## v0.1.0 - 2026-09-07

First release: media player, sensors and timecode parsing over the REST API.
