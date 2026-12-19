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
from .const import MESSAGE_OK
from .coordinator import OnTheAirVideoCoordinator, OnTheAirVideoData
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class OnTheAirVideoSensorDescription(SensorEntityDescription):
    """Describes an OnTheAir Video sensor."""

    value_fn: Callable[[OnTheAirVideoCoordinator, OnTheAirVideoData], Any]
    attrs_fn: Callable[[OnTheAirVideoData], dict[str, Any]] | None = None
    # Shows the running clock: only while such a sensor is enabled are
    # clock-only push messages published at all (at most once a second).
    clock: bool = False
    # Stays available while OnTheAir Video is unreachable.
    always_available: bool = False
    coordinator_attrs_fn: Callable[[OnTheAirVideoCoordinator], dict[str, Any] | None] | None = None


def _message_attrs(coordinator: OnTheAirVideoCoordinator) -> dict[str, Any] | None:
    """Return when and for which command the last message came."""
    message = coordinator.last_message
    if message is None:
        return None
    return {
        "command": message["command"],
        "time": message["time"].isoformat(),
        "http_status": message["status"],
    }


def _seconds(value: float | None) -> float | None:
    """Return positive seconds with one decimal."""
    if value is None:
        return None
    return round(abs(value), 1)


SENSORS: tuple[OnTheAirVideoSensorDescription, ...] = (
    # Operating feedback of OnTheAir Video (a refused command, ...), as its
    # own web interface shows it; kept out of the Home Assistant log.
    OnTheAirVideoSensorDescription(
        key="last_message",
        translation_key="last_message",
        always_available=True,
        value_fn=lambda coordinator, _: (
            coordinator.last_message["message"] if coordinator.last_message else MESSAGE_OK
        ),
        coordinator_attrs_fn=_message_attrs,
    ),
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
        value_fn=lambda _, data: (
            data.playlist or (data.playlist_info.name if data.playlist_info else None)
        ),
    ),
    OnTheAirVideoSensorDescription(
        key="next_clip",
        translation_key="next_clip",
        value_fn=lambda _, data: data.next_title,
    ),
    # Timestamps render as a live countdown in the frontend ("in 3 minutes")
    # without Home Assistant writing a new state every second.
    OnTheAirVideoSensorDescription(
        key="clip_ends",
        translation_key="clip_ends",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda _, data: data.clip_ends_at,
    ),
    OnTheAirVideoSensorDescription(
        key="playlist_ends",
        translation_key="playlist_ends",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda _, data: data.playlist_ends_at,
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
    # Running clocks: off by default because they write a new state every
    # second. Prefer "Clip ends" for dashboards and automations.
    OnTheAirVideoSensorDescription(
        key="timecode",
        translation_key="timecode",
        entity_registry_enabled_default=False,
        clock=True,
        value_fn=lambda _, data: data.timecode,
    ),
    OnTheAirVideoSensorDescription(
        key="elapsed",
        translation_key="elapsed",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        clock=True,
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
        clock=True,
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
        key="video_output",
        translation_key="video_output",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _, data: data.playlist_info.player if data.playlist_info else None,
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

    async def async_added_to_hass(self) -> None:
        """Ask for running-clock updates only while a clock sensor exists."""
        await super().async_added_to_hass()
        if self.entity_description.clock:
            self.coordinator.clock_listeners += 1

    async def async_will_remove_from_hass(self) -> None:
        """Stop the running-clock updates when no clock sensor is left."""
        if self.entity_description.clock:
            self.coordinator.clock_listeners = max(self.coordinator.clock_listeners - 1, 0)
        await super().async_will_remove_from_hass()

    @property
    def available(self) -> bool:
        """Return availability; the message sensor stays available."""
        return self.entity_description.always_available or super().available

    @property
    def native_value(self) -> str | float | datetime | None:
        """Return the sensor value."""
        if self.entity_description.always_available:
            return self.entity_description.value_fn(self.coordinator, self.coordinator.data)
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator, self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        if self.entity_description.coordinator_attrs_fn is not None:
            return self.entity_description.coordinator_attrs_fn(self.coordinator)
        if self.coordinator.data is None or self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
