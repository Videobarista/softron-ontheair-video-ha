"""Data coordinator for Softron OnTheAir Video.

Sources
-------
* ``GET /playback/playing`` (polled): a full snapshot of the playing playlist.
  It replaces everything polled before, so fields that disappear (OnTheAir
  Video only sends clip fields while a playlist plays) really disappear.
* WebSocket ``playback_timing_changed`` messages (pushed, many per second):
  partial updates that are merged on top of the last snapshot.
* ``GET /playlists/{id}``: playlist properties (loop, chain, cue, shuffle,
  time markers, video output). One small request every few seconds, from the
  push stream while a clip plays and from the poll otherwise.
* ``GET /playlists/{id}/items``: the clip list, for "Next clip". Re-read when
  the clip on air changes, when the playlist's size or duration changes, and
  once a minute while a clip plays. A change of loop or shuffle is worked out
  from the list already in memory.
* ``GET /info``: version and computer name, once per connection.

Every clock value remembers when it arrived. A remaining time from a snapshot
taken 20 seconds ago is 20 seconds older than it looks; using it as if it were
fresh is what makes countdowns jump.

Recorder friendliness
---------------------
* The media player position is only re-anchored when it jumps (seek, pause,
  new clip); in between the frontend extrapolates it.
* "Clip ends", "Playlist ends" and "Next live starts" are timestamps, which
  the frontend renders as live countdowns without any state being written.
* Clock-only push messages are not published at all unless an entity that
  shows the running clock (elapsed, remaining, timecode) is enabled, and
  then at most once a second.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoClient,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
)
from .const import (
    CONF_COMPUTER_NAME,
    CONTROL_LEVEL,
    DEFAULT_FPS,
    DOMAIN,
    EVENT_MESSAGE,
    FRONT_RETRY_INTERVAL,
    HEARTBEAT_INTERVAL,
    ISSUE_ACCESS_LEVEL,
    ITEMS_REFRESH_INTERVAL,
    MAX_PLAYLIST_SCAN,
    MAX_STRING_LENGTH,
    MESSAGE_UNREACHABLE,
    PLAYLIST_CHECK_INTERVAL,
)
from .timecode import format_hhmmss, format_timecode, parse_timecode

if TYPE_CHECKING:
    from . import OnTheAirVideoConfigEntry

_LOGGER = logging.getLogger(__name__)

# Push messages use slightly different names than the REST snapshot; both are
# normalised to the REST names (from Softron's API documentation).
_PUSH_RENAMES = {
    "item_elapsed_time": "item_elapsed",
    "item_remaining_time": "item_remaining",
    "item_duration_time": "item_duration",
    "playlist_elapsed_time": "playlist_elapsed",
    "playlist_remaining_time": "playlist_remaining",
}
# Fields that only describe a clip on air; dropped when playback stops.
_ITEM_FIELDS = (
    "item_display_name",
    "item_name",
    "item_filename",
    "item_unique_id",
    "item_elapsed",
    "item_remaining",
    "item_duration",
)
# Clip types from Softron's documentation (enum clip_type).
_CLIP_TYPE_COMMENT = 3
_CLIP_TYPE_LIVE = 4

# A countdown timestamp is only rewritten when it drifts more than this; small
# jitter between updates must not create a new recorder row.
_TIMESTAMP_TOLERANCE = timedelta(seconds=2)
# Same idea for the media player position anchor.
_POSITION_TOLERANCE = 1.5
# Clock-only push messages are published at most this often (when needed).
_CLOCK_PUBLISH_INTERVAL = timedelta(seconds=1)
# A push stream counts as live while its last message is this recent.
_PUSH_FRESH = timedelta(seconds=1.5)
# After a command the polled snapshot is trusted over the push stream.
_COMMAND_WINDOW = timedelta(seconds=3)
# Refresh after a command quickly; Home Assistant's default waits 10 s.
_REQUEST_REFRESH_COOLDOWN = 0.5
_NEVER = datetime.min.replace(tzinfo=dt_util.UTC)
# At most this many commands per period reach OnTheAir Video.
_COMMAND_LIMIT = 10
_COMMAND_PERIOD = timedelta(seconds=1)


def _clean_str(value: Any) -> str | None:
    """Return ``value`` as a bounded, printable string, or None."""
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    text = "".join(ch for ch in str(value) if ch.isprintable()).strip()
    if not text:
        return None
    return text[:MAX_STRING_LENGTH]


def _bool(value: Any) -> bool | None:
    """Return a JSON boolean, or None when the field is missing or odd."""
    return value if isinstance(value, bool) else None


def _number(value: Any) -> float | None:
    """Return a non-negative number of seconds from a number or a timecode."""
    seconds = parse_timecode(value)
    if seconds is None:
        return None
    return abs(seconds)


@dataclass(frozen=True)
class PlaylistInfo:
    """Properties of one playlist."""

    unique_id: str | None = None
    name: str | None = None
    loop: bool | None = None
    chain: bool | None = None
    cue: bool | None = None
    shuffle: bool | None = None
    time_markers: bool | None = None
    is_front: bool | None = None
    playing: bool = False
    # Output device and format, eg. "Virtual Output (1080i 59.94)".
    player: str | None = None


@dataclass(frozen=True)
class OnTheAirVideoData:
    """Normalised, recorder-friendly snapshot."""

    available: bool = False

    status: str | None = None
    is_playing: bool = False
    is_paused: bool = False
    # OnTheAir Video's lock (its interface protected against changes).
    is_locked: bool | None = None
    title: str | None = None
    item_unique_id: str | None = None
    playlist: str | None = None
    playlist_unique_id: str | None = None
    playlist_info: PlaylistInfo | None = None
    next_title: str | None = None
    next_live: str | None = None
    fps: float = DEFAULT_FPS

    # Clock values (seconds) as last reported; these move all the time.
    elapsed: float | None = None
    remaining: float | None = None
    duration: float | None = None

    # Stable values derived from the clock.
    position: float | None = None
    position_updated_at: datetime | None = None
    clip_ends_at: datetime | None = None
    playlist_ends_at: datetime | None = None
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

    @property
    def timecode(self) -> str | None:
        """Position in the clip as HH:MM:SS:FF."""
        return format_timecode(self.elapsed, self.fps)


def _significant(data: OnTheAirVideoData) -> tuple[Any, ...]:
    """Return the fields whose change must reach Home Assistant at once."""
    return (
        data.available,
        data.status,
        data.is_playing,
        data.is_paused,
        data.is_locked,
        data.title,
        data.playlist,
        data.playlist_info,
        data.next_title,
        data.next_live,
        data.duration,
        data.position_updated_at,
        data.clip_ends_at,
        data.playlist_ends_at,
        data.next_live_at,
    )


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
            request_refresh_debouncer=Debouncer(
                hass, _LOGGER, cooldown=_REQUEST_REFRESH_COOLDOWN, immediate=True
            ),
        )
        self.client = client
        self.fallback_fps = fallback_fps
        self.host_is_local = True
        self.info: dict[str, Any] = {}
        # Entities that show the running clock register here; without them
        # clock-only push messages are never published.
        self.clock_listeners = 0

        self._scan_interval = timedelta(seconds=scan_interval)
        self._polled: dict[str, Any] = {}
        self._polled_at = dt_util.utcnow()
        self._pushed: dict[str, Any] = {}
        self._pushed_times: dict[str, datetime] = {}
        self._pushed_at = dt_util.utcnow()
        self._taken_from_push: set[str] = set()
        self._command_at = datetime.min.replace(tzinfo=dt_util.UTC)
        self._recent_commands: deque[datetime] = deque()
        self._push_active = False
        self._push_logged = False
        self._logged_payload = False
        self._last_publish = datetime.min.replace(tzinfo=dt_util.UTC)

        self._playlist_info: PlaylistInfo | None = None
        self._playlist_refresh_needed = True
        self._playlist_checked_at = _NEVER
        self._playlist_signature: tuple[Any, ...] | None = None
        self._playlist_lock = asyncio.Lock()
        self._watch_started_at = _NEVER
        self._logged_playlist = False
        self._front_id: str | None = None
        self._front_retry_at = _NEVER
        # The last message of OnTheAir Video (a refused command, ...).
        self.last_message: dict[str, Any] | None = None
        self._items: list[dict[str, Any]] = []
        self._items_key: tuple[str | None, str | None] = (None, None)
        self._items_failed_key: tuple[str | None, str | None] | None = None
        self._items_read_at = _NEVER
        self._next_inputs: tuple[bool, bool] = (False, False)
        self._next_title: str | None = None
        self._next_live_from_items: str | None = None
        self._item_fps: float | None = None
        self._info_needed = True
        self._reachable = True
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
            self._pushed = {}
            self._pushed_times = {}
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

        While push messages arrive they are authoritative for every field they
        carry; polling only fills in what push does not send (playlist name,
        playlist remaining, next live).
        """
        if not self._push_logged:
            self._push_logged = True
            _LOGGER.debug("First push payload keys: %s", sorted(payload)[:40])

        self.set_push_active(True)
        self._pushed_at = dt_util.utcnow()
        for key, value in payload.items():
            name = _PUSH_RENAMES.get(key, key)
            self._pushed[name] = value
            self._pushed_times[name] = self._pushed_at

        data = self._build(available=True)
        previous = self.data
        if previous is None or _significant(data) != _significant(previous):
            self._last_publish = self._pushed_at
            self.async_set_updated_data(data)
            if previous is not None and (
                data.item_unique_id != previous.item_unique_id
                or data.playlist_unique_id != previous.playlist_unique_id
                or data.status != previous.status
            ):
                # New clip, playlist or status: fetch what push does not carry
                # (playlist name, next clip, next live) right away.
                self.config_entry.async_create_background_task(
                    self.hass, self.async_request_refresh(), name="OnTheAir Video resync"
                )
        elif (
            self.clock_listeners > 0
            and self._pushed_at - self._last_publish >= _CLOCK_PUBLISH_INTERVAL
        ):
            self._last_publish = self._pushed_at
            self.async_set_updated_data(data)

        # While a clip plays the push stream is what ticks; the poll is only a
        # slow heartbeat then. Use the stream to look at the playlist now and
        # then, so a change of loop, shuffle, ... shows within seconds.
        if (
            self._pushed_at - self._watch_started_at >= timedelta(seconds=PLAYLIST_CHECK_INTERVAL)
            and not self._playlist_lock.locked()
        ):
            self._watch_started_at = self._pushed_at
            self.config_entry.async_create_background_task(
                self.hass, self._async_watch_playlist(), name="OnTheAir Video playlist check"
            )

    async def _async_watch_playlist(self) -> None:
        """Check the playlist between polls; publish only a real change."""
        if self._playlist_lock.locked() or self.data is None or not self.data.available:
            return
        before = (self._playlist_info, self._next_title, self._next_live_from_items)
        try:
            async with self._playlist_lock:
                merged = self._merged()
                await self._async_update_playlist(merged)
                await self._async_update_items(merged)
        except ConfigEntryAuthFailed:
            return  # the next poll starts re-authentication
        if (self._playlist_info, self._next_title, self._next_live_from_items) != before:
            self.async_set_updated_data(self._build(available=True))

    # -- polling -------------------------------------------------------

    async def _async_update_data(self) -> OnTheAirVideoData:
        """Poll the application."""
        try:
            polled = await self.client.async_get_playing()
        except OnTheAirVideoAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except OnTheAirVideoConnectionError as err:
            # The Mac is off or OnTheAir Video is not running. That is normal
            # use, not a fault: the media player shows "off", the rest is
            # unavailable, and the log gets one info line (and one when back).
            if self._reachable:
                self._reachable = False
                _LOGGER.info(
                    "%s is not reachable (%s); will keep trying",
                    self.config_entry.title,
                    type(err.__cause__).__name__ if err.__cause__ else err,
                )
            self._info_needed = True
            self.client.invalidate_token()
            self._pushed = {}
            self._pushed_times = {}
            offline = OnTheAirVideoData(available=False, fps=self.fallback_fps)
            self._previous = offline
            return offline
        except OnTheAirVideoError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="unexpected_response",
                translation_placeholders={"error": str(err)},
            ) from err

        if not self._reachable:
            self._reachable = True
            _LOGGER.info("%s is reachable again", self.config_entry.title)
            if self.last_message and self.last_message["message"] == MESSAGE_UNREACHABLE:
                self.last_message = None

        now = dt_util.utcnow()
        if (
            self._push_is_fresh(now)
            and _status_kind(polled) == "stopped"
            and _status_kind(self._pushed) == "playing"
        ):
            # Contradicts the push stream of a moment ago (some versions lag
            # in their REST status). Keep the previous snapshot rather than
            # let the status flicker.
            _LOGGER.debug("Ignoring a 'stopped' snapshot while push reports playing")
        else:
            # A snapshot replaces everything polled before it.
            self._polled = polled
            self._polled_at = now

        if not self._logged_payload:
            self._logged_payload = True
            _LOGGER.debug("Playback payload keys: %s", sorted(polled)[:40])

        if self._info_needed:
            await self._async_update_info()

        async with self._playlist_lock:
            merged = self._merged()
            await self._async_update_playlist(merged)
            await self._async_update_items(merged)

        self.check_access_level()
        return self._build(available=True)

    async def _optional(self, coro: Any, quiet: bool = False) -> Any:
        """Await a secondary call; its failure must not fail the whole poll."""
        try:
            return await coro
        except OnTheAirVideoAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except OnTheAirVideoError as err:
            if not quiet:
                _LOGGER.debug("Optional request failed: %s", err)
            return None

    async def _async_update_info(self) -> None:
        """Read version and computer name once per connection."""
        info = await self._optional(self.client.async_get_info())
        if not isinstance(info, dict):
            return
        self._info_needed = False
        self.info = info
        self.apply_device_info()
        self._remember_identity()

    def _remember_identity(self) -> None:
        """Keep the computer name in the entry, so a new address can be followed.

        Discovery uses it to recognise this instance when the Mac comes back
        with another IP address.
        """
        computer_name = _clean_str(self.info.get("computer_name"))
        entry = self.config_entry
        if computer_name and entry.data.get(CONF_COMPUTER_NAME) != computer_name:
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_COMPUTER_NAME: computer_name}
            )

    def check_access_level(self) -> None:
        """Raise a repair when the login may not control playback; clear it after."""
        level = self.client.access_level
        issue_id = f"{ISSUE_ACCESS_LEVEL}_{self.config_entry.entry_id}"
        if level is not None and level < CONTROL_LEVEL:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_ACCESS_LEVEL,
                translation_placeholders={
                    "title": self.config_entry.title,
                    "level": str(level),
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def apply_device_info(self) -> None:
        """Put the version and application name from /info on the device."""
        if not self.info:
            return
        registry = dr.async_get(self.hass)
        device = next(
            (
                device
                for device in dr.async_entries_for_config_entry(
                    registry, self.config_entry.entry_id
                )
                if (DOMAIN, self.config_entry.entry_id) in device.identifiers
            ),
            None,
        )
        if device is None:
            return
        version = _clean_str(self.info.get("application_version"))
        build = _clean_str(self.info.get("application_build_number"))
        registry.async_update_device(
            device.id,
            model=_clean_str(self.info.get("application_name")) or device.model,
            sw_version=f"{version} ({build})" if version and build else version,
        )

    async def _async_update_playlist(self, merged: dict[str, Any]) -> None:
        """Refresh the properties of the playlist on air (or the front one)."""
        now = dt_util.utcnow()
        playing_id = _clean_str(merged.get("playlist_unique_id"))
        known_id = self._playlist_info.unique_id if self._playlist_info else None
        changed = playing_id is not None and playing_id != known_id
        due = now - self._playlist_checked_at >= timedelta(seconds=PLAYLIST_CHECK_INTERVAL)
        if not (changed or due or self._playlist_refresh_needed):
            return
        self._playlist_refresh_needed = False
        self._playlist_checked_at = now

        if playing_id is not None:
            data = await self._optional(self.client.async_get_playlist(playing_id))
            if isinstance(data, dict):
                # The playlist on air is where a later "play" starts too.
                self._front_id = playing_id
                self._set_playlist(data, playing=True)
            return

        # Nothing plays: show the front playlist, the one a "play" would start.
        if now < self._front_retry_at:
            return
        front = await self._async_find_front_playlist()
        if front is None:
            # No playlist open: look again in a while, not on every poll.
            self._front_retry_at = now + timedelta(seconds=FRONT_RETRY_INTERVAL)
            self._playlist_info = None
            self._playlist_signature = None
            return
        self._front_retry_at = _NEVER
        self._front_id = _clean_str(front.get("unique_id")) or self._front_id
        self._set_playlist(front, playing=False)

    def _set_playlist(self, data: dict[str, Any], playing: bool) -> None:
        """Store playlist properties; a changed clip list is read again."""
        if not self._logged_playlist:
            self._logged_playlist = True
            _LOGGER.debug("Playlist payload keys: %s", sorted(data)[:40])
        info = _playlist_info(data, playing=playing)
        signature = (info.unique_id, data.get("total_items"), data.get("duration"))
        if self._playlist_signature is not None and signature != self._playlist_signature:
            # Clips added, removed or changed: "Next clip" must be worked out
            # from the new list.
            self._items_key = (None, None)
        self._playlist_signature = signature
        self._playlist_info = info

    async def _async_find_front_playlist(self) -> dict[str, Any] | None:
        """Find the front playlist without a "list all" call being guaranteed.

        First the last one found (or the last one on air), then the list
        Softron's sample pages use. Only when that list is not available, by
        index: indexes follow the opening order and are not reused, so a closed
        playlist leaves a gap that is skipped. An answered, empty list means no
        playlist is open: one request, not a scan.
        """
        if self._front_id is not None:
            data = await self._optional(self.client.async_get_playlist(self._front_id))
            if isinstance(data, dict) and data.get("is_front") is not False:
                return data

        listed = await self._optional(self.client.async_get_playlists())
        candidates: list[str | int] = [
            unique_id
            for item in (listed if isinstance(listed, list) else [])
            if (unique_id := _clean_str(item.get("unique_id"))) and unique_id != self._front_id
        ]
        scanning = not isinstance(listed, list)
        if scanning:
            candidates = list(range(MAX_PLAYLIST_SCAN))

        first: dict[str, Any] | None = None
        for candidate in candidates:
            data = await self._optional(self.client.async_get_playlist(candidate), quiet=scanning)
            if not isinstance(data, dict):
                continue  # closed playlist: its index stays empty
            first = first or data
            if data.get("is_front") is True:
                return data
        if first is None:
            _LOGGER.debug(
                "No open playlist found (%s)",
                f"indexes 0-{MAX_PLAYLIST_SCAN - 1} checked"
                if scanning
                else f"{len(candidates)} listed",
            )
        return first

    def request_playlist_refresh(self) -> None:
        """Re-read playlist properties on the next poll (after a change)."""
        self._playlist_refresh_needed = True
        self._front_retry_at = _NEVER

    def clear_message(self) -> None:
        """A command was accepted: the Last message goes back to OK."""
        if self.last_message is not None:
            self.last_message = None
            self.async_update_listeners()

    def add_message(self, message: str, command: str, status: int | None = None) -> None:
        """Show operating feedback of OnTheAir Video in Home Assistant.

        Refused commands are feedback, not faults: they go to the Last message
        sensor and an event, never to the Home Assistant log.
        """
        now = dt_util.utcnow()
        self.last_message = {
            "message": message,
            "command": command,
            "time": now,
            "status": status,
        }
        self.hass.bus.async_fire(
            EVENT_MESSAGE,
            {
                "entry_id": self.config_entry.entry_id,
                "message": message,
                "command": command,
            },
        )
        self.async_update_listeners()

    async def _async_update_items(self, merged: dict[str, Any]) -> None:
        """Work out the next clip; read the clip list only when needed."""
        playlist_id = _clean_str(merged.get("playlist_unique_id"))
        item_id = _clean_str(merged.get("item_unique_id"))
        key = (playlist_id, item_id)
        if playlist_id is None or item_id is None:
            self._items_key = key
            self._next_title = None
            self._next_live_from_items = None
            return

        info = self._playlist_info
        inputs = (bool(info and info.loop), bool(info and info.shuffle))
        now = dt_util.utcnow()
        stale = now - self._items_read_at >= timedelta(seconds=ITEMS_REFRESH_INTERVAL)
        if key == self._items_key and not stale:
            if inputs != self._next_inputs:
                # Loop or shuffle switched: same list, other answer.
                self._work_out_next(item_id, inputs)
            return
        if key == self._items_failed_key and not stale:
            return

        self._items_read_at = now
        items = await self._optional(self.client.async_get_playlist_items(playlist_id))
        if not isinstance(items, list):
            self._items_failed_key = key
            return
        self._items = items
        self._items_key = key
        self._items_failed_key = None
        self._work_out_next(item_id, inputs)

    def _work_out_next(self, item_id: str, inputs: tuple[bool, bool]) -> None:
        """Compute next clip, next live and frame rate from the clip list."""
        self._next_inputs = inputs
        loop, shuffle = inputs
        self._next_title, self._next_live_from_items, self._item_fps = _next_from_items(
            self._items, item_id, loop=loop, shuffle=shuffle
        )

    # -- normalising ---------------------------------------------------

    def _push_is_fresh(self, now: datetime) -> bool:
        """Return True while push messages stream in and no command just went out.

        A streaming push is the truth for what it carries; right after a
        command (pause, stop, ...) the next poll is, because the push stream
        may simply go quiet instead of announcing the change.
        """
        return (
            self._push_active
            and now - self._pushed_at < _PUSH_FRESH
            and now - self._command_at > _COMMAND_WINDOW
        )

    def _merged(self) -> dict[str, Any]:
        """Combine snapshot and push: per field the newest value wins."""
        now = dt_util.utcnow()
        fresh = self._push_is_fresh(now)
        merged = dict(self._polled)
        self._taken_from_push = set()
        for key, value in self._pushed.items():
            if fresh or self._pushed_times.get(key, now) >= self._polled_at:
                merged[key] = value
                self._taken_from_push.add(key)
        if _status_kind(merged) == "stopped":
            for key in _ITEM_FIELDS:
                merged.pop(key, None)
        return merged

    def _source_time(self, key: str) -> datetime:
        """Return when the value used for ``key`` was measured."""
        if key in self._taken_from_push:
            return self._pushed_times.get(key, self._pushed_at)
        return self._polled_at

    def note_command(self) -> bool:
        """Remember that a command goes out; False when commands come too fast.

        A runaway automation must not flood the playout Mac. Normal use, even
        pressing a button rapidly, stays far below the limit.
        """
        now = dt_util.utcnow()
        while self._recent_commands and now - self._recent_commands[0] >= _COMMAND_PERIOD:
            self._recent_commands.popleft()
        if len(self._recent_commands) >= _COMMAND_LIMIT:
            return False
        self._recent_commands.append(now)
        self._command_at = now
        return True

    def _build(self, available: bool) -> OnTheAirVideoData:
        """Turn the raw payloads into a normalised snapshot."""
        merged = self._merged()
        now = dt_util.utcnow()

        kind = _status_kind(merged)
        is_paused = kind == "paused"
        is_playing = kind == "playing"

        fps = self._item_fps or self.fallback_fps

        elapsed = _number(merged.get("item_elapsed"))
        remaining = _number(merged.get("item_remaining"))
        duration = _number(merged.get("item_duration"))
        if duration is None and elapsed is not None and remaining is not None:
            duration = elapsed + remaining
        elapsed_at = self._source_time("item_elapsed")
        remaining_at = self._source_time("item_remaining")
        if elapsed is None and duration is not None and remaining is not None:
            elapsed = max(duration - remaining, 0.0)
            elapsed_at = remaining_at

        title = _clean_str(
            merged.get("item_display_name")
            or merged.get("item_name")
            or merged.get("item_filename")
        )
        playlist_id = _clean_str(merged.get("playlist_unique_id"))
        info = self._playlist_info
        playlist_name = _clean_str(merged.get("playlist_display_name"))
        if playlist_name is None and info is not None and info.unique_id == playlist_id:
            playlist_name = info.name

        # Clock values become absolute times based on when they were measured.
        position, position_updated_at = self._anchor_position(
            elapsed, elapsed_at, is_playing, title, now
        )
        clip_ends_at = self._stable(
            self._previous.clip_ends_at,
            remaining_at + timedelta(seconds=remaining)
            if remaining is not None and is_playing
            else None,
        )
        playlist_remaining = _number(merged.get("playlist_remaining"))
        playlist_ends_at = self._stable(
            self._previous.playlist_ends_at,
            self._source_time("playlist_remaining") + timedelta(seconds=playlist_remaining)
            if playlist_remaining is not None and is_playing
            else None,
        )
        until_live = _number(merged.get("remaining_time_until_next_live"))
        next_live_at = self._stable(
            self._previous.next_live_at,
            self._source_time("remaining_time_until_next_live") + timedelta(seconds=until_live)
            if until_live is not None and is_playing
            else None,
        )
        next_live = _clean_str(merged.get("next_live_display_name"))
        if next_live is None and kind != "stopped":
            next_live = self._next_live_from_items

        data = OnTheAirVideoData(
            available=available,
            status=_clean_str(merged.get("playback_status")) or _status_label(kind),
            is_playing=is_playing,
            is_paused=is_paused,
            is_locked=_bool(merged.get("is_locked")),
            title=title,
            item_unique_id=_clean_str(merged.get("item_unique_id")),
            playlist=playlist_name,
            playlist_unique_id=playlist_id,
            playlist_info=info,
            next_title=self._next_title if kind != "stopped" else None,
            next_live=next_live,
            fps=fps,
            elapsed=elapsed,
            remaining=remaining,
            duration=duration,
            position=position,
            position_updated_at=position_updated_at,
            clip_ends_at=clip_ends_at,
            playlist_ends_at=playlist_ends_at,
            next_live_at=next_live_at,
            raw={
                "playback": self._polled,
                "push": self._pushed,
                "playlist": asdict(info) if info else None,
                "info": self.info,
                "items_count": len(self._items),
            },
        )
        self._previous = data
        return data

    def _anchor_position(
        self,
        elapsed: float | None,
        measured_at: datetime,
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
                expected += (measured_at - previous.position_updated_at).total_seconds()
            if abs(expected - elapsed) <= _POSITION_TOLERANCE:
                return previous.position, previous.position_updated_at

        # The value was measured at ``measured_at``; that is the anchor time,
        # never "now" (a snapshot can be seconds old).
        return elapsed, min(measured_at, now)

    @staticmethod
    def _stable(previous: datetime | None, current: datetime | None) -> datetime | None:
        """Keep the previous timestamp when it is still within tolerance."""
        if current is None:
            return None
        if previous is not None and abs(current - previous) <= _TIMESTAMP_TOLERANCE:
            return previous
        return current.replace(microsecond=0)


def _status_kind(state: dict[str, Any]) -> str:
    """Return "playing", "paused" or "stopped"."""
    status = state.get("playback_status")
    if isinstance(status, str) and status.strip():
        lowered = status.lower()
        if "paus" in lowered:
            return "paused"
        if "play" in lowered:
            return "playing"
        return "stopped"
    if _bool(state.get("is_paused")):
        return "paused"
    if _bool(state.get("is_playing")):
        return "playing"
    return "stopped"


def _status_label(kind: str) -> str:
    """Return a readable status when OnTheAir Video sent none."""
    return {"playing": "Playing", "paused": "Paused"}.get(kind, "Stopped")


def _playlist_info(data: dict[str, Any], playing: bool) -> PlaylistInfo:
    """Return the properties of a playlist object."""
    return PlaylistInfo(
        unique_id=_clean_str(data.get("unique_id")),
        name=_clean_str(data.get("name")),
        loop=_bool(data.get("loop")),
        chain=_bool(data.get("chain")),
        cue=_bool(data.get("cue")),
        shuffle=_bool(data.get("shuffle")),
        time_markers=_bool(data.get("enable_clocked_items")),
        is_front=_bool(data.get("is_front")),
        playing=playing,
        player=_clean_str(data.get("player_description")),
    )


def _playable(item: dict[str, Any]) -> bool:
    """Return True for a clip that will really play (no comment, not disabled)."""
    return (
        item.get("clip_type") != _CLIP_TYPE_COMMENT
        and item.get("is_disabled") is not True
        and bool(item.get("unique_id"))
    )


def _item_name(item: dict[str, Any]) -> str | None:
    """Return the display name of a playlist item."""
    return _clean_str(item.get("name") or item.get("filename"))


def _next_from_items(
    items: list[dict[str, Any]], current_id: str, loop: bool, shuffle: bool
) -> tuple[str | None, str | None, float | None]:
    """Return (next clip, next live clip, frame rate of the current clip)."""
    index = next((i for i, item in enumerate(items) if item.get("unique_id") == current_id), None)
    if index is None:
        return None, None, None

    fps = parse_timecode(items[index].get("frames_per_second"))
    fps = fps if fps and 0 < fps <= 240 else None

    # A clip set as "Play next" wins over the playlist order.
    cued = next((item for item in items if item.get("is_cued_as_next") is True), None)

    order = items[index + 1 :]
    if loop:
        order = order + items[: index + 1]
    upcoming = [item for item in order if _playable(item)]

    if cued is not None:
        next_title = _item_name(cued)
    elif shuffle:
        next_title = None  # Shuffle: OnTheAir Video picks at random.
    else:
        next_title = _item_name(upcoming[0]) if upcoming else None

    next_live = next(
        (_item_name(item) for item in upcoming if item.get("clip_type") == _CLIP_TYPE_LIVE),
        None,
    )
    return next_title, next_live, fps
