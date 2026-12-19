"""Switches for Softron OnTheAir Video."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .coordinator import OnTheAirVideoCoordinator
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_entities([OnTheAirVideoTimeMarkers(entry.runtime_data)])


class OnTheAirVideoTimeMarkers(OnTheAirVideoEntity, SwitchEntity):
    """Time markers (clocked items): start clips at their set time.

    OnTheAir Video switches them on all playlists at once (4.5.7 and newer).
    The state shown is the one of the playlist on air, or the front playlist.
    """

    _attr_translation_key = "time_markers"

    def __init__(self, coordinator: OnTheAirVideoCoordinator) -> None:
        """Initialise the switch."""
        super().__init__(coordinator, "time_markers")

    @property
    def is_on(self) -> bool | None:
        """Return whether time markers are active."""
        data = self.coordinator.data
        if data is None or data.playlist_info is None:
            return None
        return data.playlist_info.time_markers

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable time markers on all playlists."""
        self.coordinator.request_playlist_refresh()
        await self._async_command(self.coordinator.client.async_set_clocked_items(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable time markers on all playlists."""
        self.coordinator.request_playlist_refresh()
        await self._async_command(self.coordinator.client.async_set_clocked_items(False))
