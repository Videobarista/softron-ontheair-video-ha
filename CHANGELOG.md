# Changelog

## v1.5.2 - 2026-12-30

### Changed
- Texts that appear twice in the config flow (host, port, username, password, HTTPS settings in the reauthentication, discovery and reconfigure steps) are references to the setup step in strings.json, as hassfest asks; the translations keep them written out.
- A test now fails when a flow text is duplicated again, and checks that the English translation matches strings.json.

## v1.5.1 - 2026-12-30

### Changed
- The status badges show in the Home Assistant Marketplace again; only the GitHub installation steps (the Marketplace button, adding the repository, manual install) are hidden there.
- A star request at the top of the README, and a GitHub stars badge.

## v1.5.0 - 2026-12-30

Aligned with the Home Assistant quality scale: Gold.

### Added
- A new IP address is followed: when the Mac comes back on another address, discovery recognises the instance by its Bonjour server name or computer name and moves the entry, instead of offering it as a new device. Only when the old address no longer answers and exactly one entry fits.
- Repair: when the login's access level is below *Modify And Control Playlists*, a repair explains why commands are refused; it disappears by itself once the level is right.
- README: Supported devices, Configuration (setup form and options), Discovery, How data is updated, Use cases, Known limitations, Troubleshooting and Quality scale sections.

### Changed
- Discovery checks an announced address without credentials: a password is never sent to an address that has not been set up.
- The Time markers switch is unavailable until OnTheAir Video reports its state, so it never switches from a guess.
- Installation now goes through the Home Assistant Marketplace; badges and install steps are left out of the Marketplace view.
- Tests use Home Assistant's own test package (`homeassistant` and `pytest-homeassistant` 2026.12.3) and fail below 95 % coverage; hassfest and HACS validation also fail on warnings.
- Dependabot groups its updates into one pull request per ecosystem.

## v1.4.0 - 2026-12-19

### Added
- Locked binary sensor: on while OnTheAir Video's interface is locked.
- The device's Visit link opens OnTheAir Video's own web interface (`/web_ui/index.html`).

### Security
- At most 10 commands a second reach OnTheAir Video; more (an automation in a loop) are skipped and reported in Last message.
- JSON nested beyond reason (REST or WebSocket) is refused cleanly instead of stopping the push connection.
- The address of the Mac no longer appears in log messages (they name the entry instead); diagnostics also hide the user name from `/info`.

### Changed
- With no playlist open, OnTheAir Video's own list of playlists is trusted: one request instead of checking 32 playlist numbers every 30 seconds. Numbers are only checked when that list is not available.
- README: shorter security section; loop, chain and the lock are read-only in OnTheAir Video's API (the earlier text suggested otherwise).

## v1.3.0 - 2026-12-19

### Added
- Video output sensor: the output device and format of the playlist (eg. "Virtual Output (1080i 59.94)"). OnTheAir Video's API can read it, not change it.

### Changed
- Last message shows `OK` instead of unknown when there is nothing to report, and goes back to `OK` as soon as a command is accepted (or OnTheAir Video is reachable again).
- Loop, Chain, Cue mode, Shuffle and Time markers are checked every 5 seconds, also while push streams (before: every few polls, which with push meant minutes). Nothing is written unless something changed.
- A change of loop or shuffle updates Next clip straight away, from the clip list in memory; clips added to or removed from the playlist on air make the list be read again, and it is refreshed once a minute while a clip plays.

### Fixed
- Loop, Chain and Cue mode went unknown after a stop when the front playlist could not be found by number: the playlist that was on air is now remembered and shown, and up to 32 playlist numbers are checked (numbers are not reused after a playlist is closed).
- With no playlist open, a newly opened playlist is found within 30 seconds, also while push updates are active (before: up to 7.5 minutes).

## v1.2.0 - 2026-12-19

### Added
- Last message sensor and `softron_ontheair_video_message` event: the reason OnTheAir Video gives when it refuses a command, shown like in its own web interface.
- Cue button: puts the first frame ready without playing (the front playlist when nothing plays, the paused clip back to its first frame); play then starts it. Refused while a clip is on air.
- Discovery suggests `user1`, OnTheAir Video's default user, with an empty password.

### Changed
- Refused commands and an unreachable OnTheAir Video no longer raise errors (which Home Assistant logged as ERROR); they go to Last message. Real faults are still raised and logged.
- OnTheAir Video being quit is logged once as info (and once when it is back) instead of as an error.
- The former Cue trigger button is now called Space bar and is disabled for new installations; Cue is the new button for cueing.
- The Time markers switch is disabled for new installations (a niche feature).

### Fixed
- After closing a playlist and opening another, the front playlist was no longer found (closed playlists leave a gap in OnTheAir Video's numbering).
- OnTheAir Video's reason for a refused command (HTTP 422) was dropped.

## v1.1.0 - 2026-12-19

### Added
- Loop, Chain and Cue mode binary sensors (and Shuffle, disabled by default) for the playlist on air, or the front playlist when nothing plays.
- Time markers switch with the real state, replacing the Enable / Disable time markers buttons (removed automatically).
- Cue trigger (space bar) button.
- Playlist ends timestamp sensor.
- Timecode sensor (`HH:MM:SS:FF`), disabled by default.
- Next clip worked out from the playlist: comments and disabled clips skipped, "Play next" respected, loop wraps around, unknown in shuffle.
- Version, build and application name on the device, from `GET /info`.
- Login with OnTheAir Video's token mechanism (`PUT /authorize`), renewed after a restart of OnTheAir Video; a clear message when the user's access level does not allow a command.

### Fixed
- Discovery: OnTheAir Video announces itself as `_ontheairvideo_http._tcp`; the IPv4 address is used.
- Clip ends, Next clip, Next live and On air now follow the fields OnTheAir Video really sends (`item_elapsed_time`, `item_remaining_time`, `playback_status`).
- Clip ends no longer jumps: a remaining time keeps the moment it was measured, and a polled snapshot no longer overrides the live push stream.
- Play on a paused clip resumes it instead of restarting the playlist; pause on a paused clip no longer resumes it.
- Pause, stop and switch changes show at once instead of after 10 seconds.
- `/playback/current_item` is no longer requested every poll.
- Uses `dr.async_entries_for_config_entry` instead of `device_registry.async_get_device`, deprecated in Home Assistant 2026.10.

### Changed
- Clock-only push messages are not passed on at all unless a clock sensor (Timecode, Elapsed, Remaining) is enabled.
- Push silence is detected after 5 seconds instead of 15.
- Commands use the documented GET requests and check OnTheAir Video's `success` answer.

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
