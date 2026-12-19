"""Binary sensors for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .coordinator import OnTheAirVideoCoordinator, OnTheAirVideoData, PlaylistInfo
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class OnTheAirVideoBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an OnTheAir Video binary sensor."""

    value_fn: Callable[[OnTheAirVideoData], bool | None]
    playlist_property: bool = False


def _playlist(fn: Callable[[PlaylistInfo], bool | None]) -> Callable[[OnTheAirVideoData], Any]:
    """Read a property of the playlist on air (or the front playlist)."""

    def value(data: OnTheAirVideoData) -> bool | None:
        return fn(data.playlist_info) if data.playlist_info else None

    return value


BINARY_SENSORS: tuple[OnTheAirVideoBinarySensorDescription, ...] = (
    OnTheAirVideoBinarySensorDescription(
        key="on_air",
        translation_key="on_air",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda data: data.is_playing,
    ),
    OnTheAirVideoBinarySensorDescription(
        key="locked",
        translation_key="locked",
        value_fn=lambda data: data.is_locked,
    ),
    OnTheAirVideoBinarySensorDescription(
        key="loop",
        translation_key="loop",
        playlist_property=True,
        value_fn=_playlist(lambda info: info.loop),
    ),
    OnTheAirVideoBinarySensorDescription(
        key="chain",
        translation_key="chain",
        playlist_property=True,
        value_fn=_playlist(lambda info: info.chain),
    ),
    OnTheAirVideoBinarySensorDescription(
        key="cue_mode",
        translation_key="cue_mode",
        playlist_property=True,
        value_fn=_playlist(lambda info: info.cue),
    ),
    OnTheAirVideoBinarySensorDescription(
        key="shuffle",
        translation_key="shuffle",
        playlist_property=True,
        entity_registry_enabled_default=False,
        value_fn=_playlist(lambda info: info.shuffle),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        OnTheAirVideoBinarySensor(coordinator, description) for description in BINARY_SENSORS
    )


class OnTheAirVideoBinarySensor(OnTheAirVideoEntity, BinarySensorEntity):
    """A single OnTheAir Video binary sensor."""

    entity_description: OnTheAirVideoBinarySensorDescription

    def __init__(
        self,
        coordinator: OnTheAirVideoCoordinator,
        description: OnTheAirVideoBinarySensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Tell which playlist a playlist property belongs to."""
        if not self.entity_description.playlist_property or self.coordinator.data is None:
            return None
        info = self.coordinator.data.playlist_info
        if info is None:
            return None
        return {"playlist": info.name, "playlist_on_air": info.playing}
