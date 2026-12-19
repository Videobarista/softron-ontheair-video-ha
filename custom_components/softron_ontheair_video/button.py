"""Buttons for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .api import OnTheAirVideoClient
from .coordinator import OnTheAirVideoCoordinator
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class OnTheAirVideoButtonDescription(ButtonEntityDescription):
    """Describes an OnTheAir Video button."""

    press_fn: Callable[[OnTheAirVideoClient], Awaitable[None]]


BUTTONS: tuple[OnTheAirVideoButtonDescription, ...] = (
    # The space bar on the playout Mac: in cue mode it starts the cued clip.
    OnTheAirVideoButtonDescription(
        key="cue_trigger",
        translation_key="cue_trigger",
        press_fn=lambda client: client.async_cue_trigger(),
    ),
    # Leave a live item, but do nothing when no live item is playing.
    OnTheAirVideoButtonDescription(
        key="skip_to_next_live",
        translation_key="skip_to_next_live",
        press_fn=lambda client: client.async_skip_next(live_only=True),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(OnTheAirVideoButton(coordinator, description) for description in BUTTONS)


class OnTheAirVideoButton(OnTheAirVideoEntity, ButtonEntity):
    """A single action button."""

    entity_description: OnTheAirVideoButtonDescription

    def __init__(
        self,
        coordinator: OnTheAirVideoCoordinator,
        description: OnTheAirVideoButtonDescription,
    ) -> None:
        """Initialise the button."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Send the command."""
        await self._async_command(self.entity_description.press_fn(self.coordinator.client))
