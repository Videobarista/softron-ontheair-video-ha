"""Diagnostics for Softron OnTheAir Video.

The raw payloads are included because Softron only publishes the full API
from the running application. They are scrubbed first: credentials, the host
and every file path or URL (which reveal folder names on the playout Mac).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import OnTheAirVideoConfigEntry
from .const import CONF_COMPUTER_NAME, CONF_SERVER_NAME

TO_REDACT_ENTRY = {
    CONF_HOST,
    CONF_USERNAME,
    CONF_PASSWORD,
    CONF_COMPUTER_NAME,
    CONF_SERVER_NAME,
}
TO_REDACT_KEYS = {
    "url",
    "path",
    "file_path",
    "filepath",
    "file_url",
    "media_url",
    "folder",
    "ip",
    "ip_address",
    "host",
    "username",
    "password",
    "token",
    "computer_name",
}
_MAX_DEPTH = 6


def _scrub(value: Any, depth: int = 0) -> Any:
    """Redact paths, URLs and secrets anywhere in a payload."""
    if depth > _MAX_DEPTH:
        return REDACTED
    if isinstance(value, dict):
        return {
            key: REDACTED if str(key).lower() in TO_REDACT_KEYS else _scrub(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item, depth + 1) for item in value[:20]]
    if isinstance(value, str):
        lowered = value.lower()
        if value.startswith(("/", "~")) or "://" in lowered or ":\\" in value:
            return REDACTED
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OnTheAirVideoConfigEntry
) -> dict[str, Any]:
    """Return diagnostics, including the scrubbed raw API payloads."""
    coordinator = entry.runtime_data
    data = coordinator.data

    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT_ENTRY),
            "options": dict(entry.options),
        },
        "connection": {
            "last_update_success": coordinator.last_update_success,
            "reachable": bool(data and data.available),
            "last_message": (
                None
                if coordinator.last_message is None
                else {
                    "message": coordinator.last_message["message"],
                    "command": coordinator.last_message["command"],
                    "time": coordinator.last_message["time"].isoformat(),
                }
            ),
            "push_active": coordinator.push_active,
            "host_is_local": coordinator.host_is_local,
            "update_interval": str(coordinator.update_interval),
            "logged_in": coordinator.client.has_credentials,
            "access_level": coordinator.client.access_level,
            "clock_listeners": coordinator.clock_listeners,
        },
        "parsed": None
        if data is None
        else {
            "status": data.status,
            "is_playing": data.is_playing,
            "is_paused": data.is_paused,
            "title": data.title,
            "playlist": data.playlist,
            "next_title": data.next_title,
            "elapsed": data.elapsed,
            "remaining": data.remaining,
            "duration": data.duration,
            "fps": data.fps,
            "next_live": data.next_live,
            "playlist_info": None
            if data.playlist_info is None
            else {
                "loop": data.playlist_info.loop,
                "chain": data.playlist_info.chain,
                "cue": data.playlist_info.cue,
                "shuffle": data.playlist_info.shuffle,
                "time_markers": data.playlist_info.time_markers,
                "playing": data.playlist_info.playing,
            },
            "clip_ends_at": data.clip_ends_at.isoformat() if data.clip_ends_at else None,
            "playlist_ends_at": (
                data.playlist_ends_at.isoformat() if data.playlist_ends_at else None
            ),
        },
        "raw": None if data is None else _redact_info(_scrub(data.raw)),
    }


def _redact_info(raw: dict[str, Any]) -> dict[str, Any]:
    """The /info "name" is a user or computer name; playlist names are kept."""
    info = raw.get("info")
    if isinstance(info, dict) and "name" in info:
        raw["info"] = {**info, "name": REDACTED}
    return raw
