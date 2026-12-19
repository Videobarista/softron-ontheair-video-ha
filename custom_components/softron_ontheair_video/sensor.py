"""Sensors for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .coordinator import OnTheAirVideoCoordinator, OnTheAirVideoData
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class OnTheAirVideoSensorDescription(SensorEntityDescription):
    """Describes an OnTheAir Video sensor."""

    value_fn: Callable[[OnTheAirVideoCoordinator, OnTheAirVideoData], Any]
    attrs_fn: Callable[[OnTheAirVideoData], dict[str, Any]] | None = None


def _seconds(value: float | None) -> float | None:
    """Return positive seconds with one decimal."""
    if value is None:
        return None
    return round(abs(value), 1)


SENSORS: tuple[OnTheAirVideoSensorDescription, ...] = (
    OnTheAirVideoSensorDescription(
        key="status",
        translation_key="status",
        value_fn=lambda _, data: data.status,
    ),
    OnTheAirVideoSensorDescription(
        key="current_clip",
        translation_key="current_clip",
        value_fn=lambda _, data: data.title,
    ),
    OnTheAirVideoSensorDescription(
        key="playlist",
        translation_key="playlist",
        value_fn=lambda _, data: data.playlist,
    ),
    OnTheAirVideoSensorDescription(
        key="next_clip",
        translation_key="next_clip",
        value_fn=lambda _, data: data.next_title,
    ),
    # A timestamp renders as a live countdown in the frontend ("in 3 minutes")
    # without Home Assistant writing a new state every second.
    OnTheAirVideoSensorDescription(
        key="clip_ends",
        translation_key="clip_ends",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda _, data: data.clip_ends_at,
    ),
    OnTheAirVideoSensorDescription(
        key="duration",
        translation_key="duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        value_fn=lambda _, data: _seconds(data.duration),
        attrs_fn=lambda data: {"timecode": data.duration_timecode},
    ),
    OnTheAirVideoSensorDescription(
        key="next_live",
        translation_key="next_live",
        entity_registry_enabled_default=False,
        value_fn=lambda _, data: data.next_live,
    ),
    OnTheAirVideoSensorDescription(
        key="next_live_starts",
        translation_key="next_live_starts",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_registry_enabled_default=False,
        value_fn=lambda _, data: data.next_live_at,
    ),
    # Every-second clocks: off by default because they write a new state each
    # poll. Prefer "Clip ends" for dashboards and automations.
    OnTheAirVideoSensorDescription(
        key="elapsed",
        translation_key="elapsed",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda _, data: _seconds(data.elapsed),
        attrs_fn=lambda data: {"timecode": data.elapsed_timecode},
    ),
    OnTheAirVideoSensorDescription(
        key="remaining",
        translation_key="remaining",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda _, data: _seconds(data.remaining),
        attrs_fn=lambda data: {"timecode": data.remaining_timecode},
    ),
    OnTheAirVideoSensorDescription(
        key="update_mode",
        translation_key="update_mode",
        device_class=SensorDeviceClass.ENUM,
        options=["push", "polling"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda coordinator, _: "push" if coordinator.push_active else "polling",
    ),
    OnTheAirVideoSensorDescription(
        key="address",
        translation_key="address",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda coordinator, _: f"{coordinator.client.host}:{coordinator.client.port}",
    ),
    OnTheAirVideoSensorDescription(
        key="fps",
        translation_key="fps",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda _, data: data.fps,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(OnTheAirVideoSensor(coordinator, description) for description in SENSORS)


class OnTheAirVideoSensor(OnTheAirVideoEntity, SensorEntity):
    """A single OnTheAir Video sensor."""

    entity_description: OnTheAirVideoSensorDescription

    def __init__(
        self,
        coordinator: OnTheAirVideoCoordinator,
        description: OnTheAirVideoSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | float | datetime | None:
        """Return the sensor value."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator, self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
