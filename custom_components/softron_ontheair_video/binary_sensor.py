"""Binary sensors for Softron OnTheAir Video."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .coordinator import OnTheAirVideoCoordinator
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_entities([OnTheAirVideoOnAir(entry.runtime_data)])


class OnTheAirVideoOnAir(OnTheAirVideoEntity, BinarySensorEntity):
    """On when a clip is playing out -- handy for a tally light."""

    _attr_translation_key = "on_air"
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator: OnTheAirVideoCoordinator) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, "on_air")

    @property
    def is_on(self) -> bool | None:
        """Return True while playing out."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.is_playing
