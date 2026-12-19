"""Media player for Softron OnTheAir Video."""

from __future__ import annotations

from datetime import datetime
import hashlib
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .const import CONF_THUMBNAIL
from .coordinator import OnTheAirVideoCoordinator
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the media player."""
    async_add_entities([OnTheAirVideoMediaPlayer(entry.runtime_data)])


class OnTheAirVideoMediaPlayer(OnTheAirVideoEntity, MediaPlayerEntity):
    """The playout channel as a media player."""

    _attr_name = None
    _attr_media_content_type = MediaType.VIDEO
    _attr_supported_features = (
        MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
    )

    def __init__(self, coordinator: OnTheAirVideoCoordinator) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, "media_player")
        self._thumbnails = coordinator.config_entry.options.get(CONF_THUMBNAIL, True)

    @property
    def available(self) -> bool:
        """Stay available so the player can show "off" when unreachable."""
        return True

    @property
    def _online(self) -> bool:
        """Return True when the last poll reached the application."""
        data = self.coordinator.data
        return self.coordinator.last_update_success and data is not None and data.available

    @property
    def state(self) -> MediaPlayerState:
        """Return the playback state."""
        if not self._online:
            return MediaPlayerState.OFF
        data = self.coordinator.data
        if data.is_paused:
            return MediaPlayerState.PAUSED
        if data.is_playing:
            return MediaPlayerState.PLAYING
        return MediaPlayerState.IDLE

    @property
    def media_title(self) -> str | None:
        """Return the clip that is on air."""
        return self.coordinator.data.title if self._online else None

    @property
    def media_playlist(self) -> str | None:
        """Return the playlist the clip belongs to."""
        return self.coordinator.data.playlist if self._online else None

    @property
    def media_duration(self) -> int | None:
        """Return the clip duration in seconds."""
        if not self._online or self.coordinator.data.duration is None:
            return None
        return round(self.coordinator.data.duration)

    @property
    def media_position(self) -> int | None:
        """Return the anchored playback position in seconds."""
        if not self._online or self.coordinator.data.position is None:
            return None
        return round(self.coordinator.data.position)

    @property
    def media_position_updated_at(self) -> datetime | None:
        """Return when the position anchor was set."""
        return self.coordinator.data.position_updated_at if self._online else None

    @property
    def media_image_hash(self) -> str | None:
        """Change the artwork whenever the clip changes, a seek or a pause."""
        if not self._thumbnails or not self._online:
            return None
        data = self.coordinator.data
        key = f"{data.title}|{data.position_updated_at}"
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return values that only change per clip (recorder friendly)."""
        if not self._online:
            return None
        data = self.coordinator.data
        info = data.playlist_info
        return {
            "playback_status": data.status,
            "duration_timecode": data.duration_timecode,
            "clip_ends_at": data.clip_ends_at.isoformat() if data.clip_ends_at else None,
            "next_clip": data.next_title,
            "next_live": data.next_live,
            "loop": info.loop if info else None,
            "chain": info.chain if info else None,
            "cue_mode": info.cue if info else None,
        }

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Return a snapshot of the video output."""
        if not self._thumbnails or not self._online:
            return None, None
        result = await self.coordinator.client.async_get_thumbnail()
        if result is None:
            return None, None
        return result

    async def async_media_play(self) -> None:
        """Resume a paused clip, otherwise start the front playlist.

        OnTheAir Video's "play" always starts a playlist from the top, so a
        paused clip must be resumed instead or it would start over.
        """
        data = self.coordinator.data
        if data is not None and data.is_paused:
            await self._async_command("resume", self.coordinator.client.async_resume())
        elif data is not None and data.is_playing:
            return  # Already playing: "play" would restart the playlist.
        else:
            await self._async_command("play", self.coordinator.client.async_play())

    async def async_media_pause(self) -> None:
        """Pause playback (OnTheAir Video's pause toggles, so only when playing)."""
        data = self.coordinator.data
        if data is None or not data.is_playing:
            return
        await self._async_command("pause", self.coordinator.client.async_pause())

    async def async_media_stop(self) -> None:
        """Stop playback."""
        await self._async_command("stop", self.coordinator.client.async_stop())

    async def async_media_next_track(self) -> None:
        """Skip to the next clip."""
        await self._async_command("skip next", self.coordinator.client.async_skip_next())

    async def async_media_previous_track(self) -> None:
        """Skip to the previous clip."""
        await self._async_command("skip previous", self.coordinator.client.async_skip_previous())
