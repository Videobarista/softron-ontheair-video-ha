"""Constants for the Softron OnTheAir Video integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "softron_ontheair_video"

MANUFACTURER: Final = "Softron"
MODEL: Final = "OnTheAir Video"

CONF_USE_HTTPS: Final = "use_https"
CONF_VERIFY_SSL: Final = "verify_ssl"
CONF_FPS: Final = "fps"
CONF_THUMBNAIL: Final = "thumbnail"
CONF_USE_WEBSOCKET: Final = "use_websocket"
# Who the instance is, so discovery can follow it to a new address: the
# computer name from /info and the Bonjour server name.
CONF_COMPUTER_NAME: Final = "computer_name"
CONF_SERVER_NAME: Final = "server_name"

DEFAULT_NAME: Final = "OnTheAir Video"
DEFAULT_PORT: Final = 8081
DEFAULT_SCAN_INTERVAL: Final = 2
DEFAULT_FPS: Final = 25.0
DEFAULT_TIMEOUT: Final = 10

# While the WebSocket delivers push updates, polling drops back to a slow
# heartbeat that only confirms the application is still answering.
HEARTBEAT_INTERVAL: Final = 30

# Playlist properties (loop, chain, cue, shuffle, ...) are checked this often
# (seconds) with one small request, and at once when the playlist on air
# changes. Nothing is published unless something really changed.
PLAYLIST_CHECK_INTERVAL: Final = 5
# The clip list itself (for "Next clip") is re-read when the playlist's size or
# duration changes, and at least this often (seconds) while a clip is on air.
ITEMS_REFRESH_INTERVAL: Final = 60
# With no playlist open, look for one again after this many seconds.
FRONT_RETRY_INTERVAL: Final = 30

# Hard safety limits on everything the application sends us. OnTheAir Video
# runs on a machine we do not control, so no single response may be allowed
# to exhaust Home Assistant's memory.
MAX_JSON_BYTES: Final = 2_000_000
# A playlist's item list is the one large response (rich clip records); it is
# only fetched when the clip on air changes.
MAX_ITEMS_JSON_BYTES: Final = 8_000_000
MAX_PLAYLIST_ITEMS: Final = 5_000
MAX_IMAGE_BYTES: Final = 8_000_000
MAX_WS_MESSAGE_BYTES: Final = 1_000_000
MAX_STRING_LENGTH: Final = 500
# How many playlist indexes are checked to find the front playlist when the
# (undocumented) list of open playlists is not available. Indexes are not
# reused after a playlist is closed, so they keep growing during a session.
MAX_PLAYLIST_SCAN: Final = 32
MAX_PLAYLISTS: Final = 50

# Fired for every message of OnTheAir Video (a refused command, ...), so
# automations can react; the same message shows in the Last message sensor.
EVENT_MESSAGE: Final = "softron_ontheair_video_message"
# OnTheAir Video's access level "Modify And Control Playlists": the lowest one
# that may control playback.
CONTROL_LEVEL: Final = 3
ISSUE_ACCESS_LEVEL: Final = "insufficient_access_level"
# What the Last message sensor shows while there is nothing to report.
MESSAGE_OK: Final = "OK"
MESSAGE_UNREACHABLE: Final = "OnTheAir Video is not reachable"
MESSAGE_LOGIN: Final = "OnTheAir Video refused the login"
MESSAGE_TOO_FAST: Final = "Too many commands at once; this one was skipped"
# OnTheAir Video's own web interface (playlist on air, controls).
WEB_UI_PATH: Final = "/web_ui/index.html"
# OnTheAir Video's default user, created when a user is added and left as is.
DEFAULT_USERNAME: Final = "user1"

# WebSocket endpoint and the subprotocol the application requires. Softron
# only sends messages to clients that announce a protocol it knows.
WS_PATH: Final = "/playback"
WS_PROTOCOL: Final = "playback_update_v1"
WS_FAILURE_LIMIT: Final = 3
