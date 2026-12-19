"""Data coordinator for Softron OnTheAir Video.

State arrives from two directions:

* polling of the REST API (always on, slowed to a heartbeat while push works)
* push messages from the WebSocket (``playback_update_v1``)

Both feed the same normaliser, so the entities never care where a value came
from.

Recorder friendliness
---------------------
A playout clock changes every frame. Writing that into Home Assistant every
second would flood the recorder database, so the coordinator turns the
moving clock into stable values:

* the media player position is only re-anchored when it jumps (seek, pause,
  new clip); in between the frontend extrapolates it, as with any media player
* "clip ends" and "next live" are timestamps, which the frontend renders as a
  live countdown without any state being written
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoClient,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
)
from .const import (
    DEFAULT_FPS,
    DOMAIN,
    HEARTBEAT_INTERVAL,
    MAX_STRING_LENGTH,
    PLAYLIST_REFRESH_EVERY,
)
from .timecode import format_hhmmss, parse_timecode

if TYPE_CHECKING:
    from . import OnTheAirVideoConfigEntry

_LOGGER = logging.getLogger(__name__)

# Softron has renamed and added payload keys across 4.x releases, so every
# value is looked up through a list of candidates. The names confirmed by
# Softron's own sample web pages come first.
_STATUS_KEYS = ("playback_status", "status", "playback_state", "state")
_PLAYING_KEYS = ("is_playing", "playing")
_PAUSED_KEYS = ("is_paused", "paused")
_TITLE_KEYS = (
    "item_display_name",  # confirmed: /playback/playing
    "display_name",
    "clip_name",
    "name",  # confirmed: playlist items
    "file_name",
    "filename",
    "title",
)
_ELAPSED_KEYS = (
    "item_elapsed",
    "elapsed_time_timecode",
    "elapsed_timecode",
    "elapsed_time",
    "elapsed",
    "current_time",
    "position",
    "playback_position",
)
_REMAINING_KEYS = (
    "item_remaining",  # confirmed: /playback/playing
    "remaining_time_timecode",
    "remaining_timecode",
    "remaining_time",
    "remaining",
    "clip_remaining_time",
)
_DURATION_KEYS = (
    "item_duration",
    "duration_timecode",
    "playback_duration",
    "duration",
    "chained_playback_duration",
    "non_chained_playback_duration",
)
_PLAYLIST_KEYS = (
    "playlist_display_name",
    "playlist_name",
    "playing_playlist_name",
    "document_name",
)
_PLAYLIST_ID_KEYS = ("playlist_unique_id", "playlist_uid")
_NEXT_KEYS = (
    "next_item_display_name",
    "play_next_item_display_name",
    "next_clip_display_name",
    "next_display_name",
)
_NEXT_LIVE_KEYS = ("next_live_display_name",)
_UNTIL_LIVE_KEYS = ("remaining_time_until_next_live",)
_FPS_KEYS = ("fps", "frame_rate", "framerate", "video_output_fps")
_VERSION_KEYS = ("version", "app_version", "application_version", "software_version")

_ITEM_CONTAINER_KEYS = ("current_item", "playing_item", "item", "playback", "clip")

# A countdown timestamp is only rewritten when it drifts more than this; small
# jitter between polls must not create a new recorder row.
_TIMESTAMP_TOLERANCE = timedelta(seconds=2)
# Same idea for the media player position anchor.
_POSITION_TOLERANCE = 1.5


def _walk(data: Any, depth: int = 0, max_depth: int = 3) -> Iterator[dict[str, Any]]:
    """Yield every dict found in ``data``, shallowest first, bounded."""
    if depth > max_depth:
        return
    if isinstance(data, dict):
        yield data
        for value in list(data.values())[:50]:
            if isinstance(value, dict):
                yield from _walk(value, depth + 1, max_depth)
    elif isinstance(data, list):
        for value in data[:5]:
            if isinstance(value, dict):
                yield from _walk(value, depth + 1, max_depth)


def _lookup(sources: list[Any], keys: tuple[str, ...]) -> Any:
    """Return the first non-empty value for ``keys`` found in ``sources``."""
    dicts = [d for source in sources for d in _walk(source)]
    for key in keys:
        for candidate in dicts:
            if key in candidate:
                value = candidate[key]
                if value not in (None, "", [], {}):
                    return value
    return None


def _significant(data: OnTheAirVideoData) -> tuple[Any, ...]:
    """Return the fields whose change must reach Home Assistant at once."""
    return (
        data.available,
        data.status,
        data.is_playing,
        data.is_paused,
        data.title,
        data.playlist,
        data.next_title,
        data.next_live,
        data.position_updated_at,
        data.clip_ends_at,
        data.next_live_at,
    )


def _clean_str(value: Any) -> str | None:
    """Return ``value`` as a bounded, printable string, or None."""
    if value is None or isinstance(value, (dict, list)):
        return None
    text = "".join(ch for ch in str(value) if ch.isprintable()).strip()
    if not text:
        return None
    return text[:MAX_STRING_LENGTH]


@dataclass(frozen=True)
class OnTheAirVideoData:
    """Normalised, recorder-friendly snapshot."""

    available: bool = False

    status: str | None = None
    is_playing: bool = False
    is_paused: bool = False
    title: str | None = None
    playlist: str | None = None
    next_title: str | None = None
    next_live: str | None = None
    fps: float = DEFAULT_FPS
    version: str | None = None

    # Raw clock values (seconds) -- these move every poll.
    elapsed: float | None = None
    remaining: float | None = None
    duration: float | None = None
    until_next_live: float | None = None

    # Stable values derived from the clock.
    position: float | None = None
    position_updated_at: datetime | None = None
    clip_ends_at: datetime | None = None
    next_live_at: datetime | None = None

    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def elapsed_timecode(self) -> str | None:
        """Elapsed time as HH:MM:SS."""
        return format_hhmmss(self.elapsed)

    @property
    def remaining_timecode(self) -> str | None:
        """Remaining time as HH:MM:SS."""
        return format_hhmmss(self.remaining)

    @property
    def duration_timecode(self) -> str | None:
        """Duration as HH:MM:SS."""
        return format_hhmmss(self.duration)


class OnTheAirVideoCoordinator(DataUpdateCoordinator[OnTheAirVideoData]):
    """Fetches, merges and normalises the playback state."""

    config_entry: OnTheAirVideoConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: OnTheAirVideoConfigEntry,
        client: OnTheAirVideoClient,
        scan_interval: int,
        fallback_fps: float,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
            always_update=False,
        )
        self.client = client
        self.fallback_fps = fallback_fps
        self.host_is_local = True
        self._scan_interval = timedelta(seconds=scan_interval)
        self._cycle = 0
        self._playback: dict[str, Any] = {}
        self._playing: dict[str, Any] | None = None
        self._current_item: dict[str, Any] | None = None
        self._playlists: list[dict[str, Any]] = []
        self._push: dict[str, Any] = {}
        self._logged_payload = False
        self._push_logged = False
        self._push_active = False
        self._last_push_publish = datetime.min.replace(tzinfo=dt_util.UTC)
        self._previous: OnTheAirVideoData = OnTheAirVideoData()

    # -- push ----------------------------------------------------------

    @property
    def push_active(self) -> bool:
        """Return True while the WebSocket delivers updates."""
        return self._push_active

    def set_push_active(self, active: bool, refresh: bool = False) -> None:
        """Switch between fast polling and the slow heartbeat.

        With ``refresh`` a poll is requested right away when push stops, so a
        quit application shows up as "off" at once instead of after the
        remainder of the slow heartbeat.
        """
        if active == self._push_active:
            return
        self._push_active = active
        self.update_interval = (
            timedelta(seconds=HEARTBEAT_INTERVAL) if active else self._scan_interval
        )
        if not active:
            self._push = {}
            if refresh:
                self.config_entry.async_create_background_task(
                    self.hass, self.async_request_refresh(), name="OnTheAir Video re-poll"
                )
        _LOGGER.debug(
            "Push updates %s; polling every %s",
            "active" if active else "inactive",
            self.update_interval,
        )

    def handle_push(self, payload: dict[str, Any]) -> None:
        """Merge a WebSocket message and publish it when it matters.

        The playout clock can send a message per frame. Entities are only
        refreshed when something visible changed, or at most once a second
        for the clock itself.
        """
        # Softron sends partial updates, so merge instead of replacing.
        self._push.update(payload)
        if not self._push_logged:
            self._push_logged = True
            _LOGGER.debug("First push payload keys: %s", sorted(payload)[:40])

        data = self._build(available=True)
        now = dt_util.utcnow()
        changed = self.data is None or _significant(data) != _significant(self.data)
        if changed or now - self._last_push_publish >= timedelta(seconds=1):
            self._last_push_publish = now
            self.async_set_updated_data(data)

    # -- polling -------------------------------------------------------

    async def _async_update_data(self) -> OnTheAirVideoData:
        """Poll the application."""
        try:
            self._playback = await self.client.async_get_playback()
        except OnTheAirVideoAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except OnTheAirVideoConnectionError as err:
            # The Mac is off or OnTheAir Video is not running.
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        except OnTheAirVideoError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="unexpected_response",
                translation_placeholders={"error": str(err)},
            ) from err

        self._playing = await self._optional(self.client.async_get_playing())
        self._current_item = await self._optional(self.client.async_get_current_item())

        if self._cycle % PLAYLIST_REFRESH_EVERY == 0:
            playlists = await self._optional(self.client.async_get_playlists())
            if playlists is not None:
                self._playlists = playlists
        self._cycle += 1

        if not self._logged_payload:
            self._logged_payload = True
            _LOGGER.debug(
                "Payload keys -- playback=%s playing=%s current_item=%s",
                sorted(self._playback)[:40],
                sorted(self._playing or {})[:40],
                sorted(self._current_item or {})[:40],
            )

        return self._build(available=True)

    async def _optional(self, coro: Any) -> Any:
        """Await a secondary call; its failure must not fail the whole poll."""
        try:
            return await coro
        except OnTheAirVideoAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except OnTheAirVideoError as err:
            _LOGGER.debug("Optional endpoint unavailable: %s", err)
            return None

    # -- normalising ---------------------------------------------------

    def _build(self, available: bool) -> OnTheAirVideoData:
        """Turn the raw payloads into a normalised snapshot."""
        playback = self._playback
        item_sources: list[Any] = []
        if self._push:
            item_sources.append(self._push)
        if self._playing:
            item_sources.append(self._playing)
        if self._current_item:
            item_sources.append(self._current_item)
        for key in _ITEM_CONTAINER_KEYS:
            value = playback.get(key)
            if isinstance(value, dict):
                item_sources.append(value)
        sources: list[Any] = [*item_sources, playback]

        fps = parse_timecode(_lookup(sources, _FPS_KEYS)) or self.fallback_fps
        if fps <= 0 or fps > 240:
            fps = self.fallback_fps

        status_raw = _clean_str(_lookup(sources, _STATUS_KEYS))
        status = status_raw.lower() if status_raw else None

        is_playing = bool(_lookup(sources, _PLAYING_KEYS))
        is_paused = bool(_lookup(sources, _PAUSED_KEYS))
        if status:
            if "paus" in status:
                is_paused = True
            elif "play" in status or "run" in status:
                is_playing = True
            elif "stop" in status or "idle" in status:
                is_playing = False
                is_paused = False

        elapsed = parse_timecode(_lookup(sources, _ELAPSED_KEYS), fps)
        remaining = parse_timecode(_lookup(sources, _REMAINING_KEYS), fps)
        duration = parse_timecode(_lookup(sources, _DURATION_KEYS), fps)
        if remaining is not None:
            remaining = abs(remaining)
        if duration is not None:
            duration = abs(duration)

        if duration is None and elapsed is not None and remaining is not None:
            duration = elapsed + remaining
        if elapsed is None and duration is not None and remaining is not None:
            elapsed = max(duration - remaining, 0.0)

        # A clip that is counting down is a clip that is playing, even when
        # the payload carries no explicit flag (as on /playback/playing).
        if (
            not is_playing
            and not is_paused
            and status is None
            and remaining is not None
            and self._previous.remaining is not None
            and remaining < self._previous.remaining
        ):
            is_playing = True

        title = _clean_str(_lookup(item_sources or sources, _TITLE_KEYS))
        playlist = self._resolve_playlist(sources)
        until_next_live = parse_timecode(_lookup(sources, _UNTIL_LIVE_KEYS), fps)

        now = dt_util.utcnow()
        position, position_updated_at = self._anchor_position(
            elapsed, is_playing and not is_paused, title, now
        )
        clip_ends_at = self._stable_timestamp(
            self._previous.clip_ends_at,
            now + timedelta(seconds=remaining)
            if remaining is not None and is_playing and not is_paused
            else None,
        )
        next_live_at = self._stable_timestamp(
            self._previous.next_live_at,
            now + timedelta(seconds=abs(until_next_live)) if until_next_live is not None else None,
        )

        data = OnTheAirVideoData(
            available=available,
            status=status_raw,
            is_playing=is_playing and not is_paused,
            is_paused=is_paused,
            title=title,
            playlist=playlist,
            next_title=_clean_str(_lookup(sources, _NEXT_KEYS)),
            next_live=_clean_str(_lookup(sources, _NEXT_LIVE_KEYS)),
            fps=fps,
            version=_clean_str(_lookup([playback], _VERSION_KEYS)),
            elapsed=elapsed,
            remaining=remaining,
            duration=duration,
            until_next_live=until_next_live,
            position=position,
            position_updated_at=position_updated_at,
            clip_ends_at=clip_ends_at,
            next_live_at=next_live_at,
            raw={
                "playback": playback,
                "playing": self._playing,
                "current_item": self._current_item,
                "playlists": self._playlists,
                "push": self._push,
            },
        )
        self._previous = data
        return data

    def _resolve_playlist(self, sources: list[Any]) -> str | None:
        """Find the name of the playlist that is on air."""
        name = _clean_str(_lookup(sources, _PLAYLIST_KEYS))
        if name:
            return name

        playlist_id = _lookup(sources, _PLAYLIST_ID_KEYS)
        if playlist_id is not None:
            for entry in self._playlists:
                if entry.get("unique_id") == playlist_id:
                    return _clean_str(entry.get("name") or entry.get("display_name"))

        if len(self._playlists) == 1:
            only = self._playlists[0]
            return _clean_str(only.get("name") or only.get("display_name"))
        return None

    def _anchor_position(
        self,
        elapsed: float | None,
        moving: bool,
        title: str | None,
        now: datetime,
    ) -> tuple[float | None, datetime | None]:
        """Keep the position anchor unless the real position jumped."""
        previous = self._previous
        if elapsed is None:
            return None, None
        elapsed = max(elapsed, 0.0)

        if (
            previous.position is not None
            and previous.position_updated_at is not None
            and previous.title == title
            and previous.is_playing == moving
        ):
            expected = previous.position
            if moving:
                expected += (now - previous.position_updated_at).total_seconds()
            if abs(expected - elapsed) <= _POSITION_TOLERANCE:
                return previous.position, previous.position_updated_at

        return elapsed, now

    @staticmethod
    def _stable_timestamp(previous: datetime | None, current: datetime | None) -> datetime | None:
        """Keep the previous timestamp when it is still within tolerance."""
        if current is None:
            return None
        if previous is not None and abs(current - previous) <= _TIMESTAMP_TOLERANCE:
            return previous
        return current.replace(microsecond=0)
