"""Buttons for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .coordinator import OnTheAirVideoCoordinator
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 1

MESSAGE_CUE_WHILE_PLAYING = "Cue is only possible while nothing plays"


def _cue(coordinator: OnTheAirVideoCoordinator) -> Awaitable[None] | None:
    """Cue without playing: the first frame stands ready, play starts it.

    Uses OnTheAir Video's own behaviour, as documented in its API:
    * nothing plays: a pause cues the front playlist (its selected clip);
    * paused: the clip on air is cued again on its first frame;
    * playing: refused, so nothing on air is ever interrupted.
    """
    data = coordinator.data
    if data is None or (not data.is_playing and not data.is_paused):
        return coordinator.client.async_cue()
    if data.is_paused and data.playlist_unique_id and data.item_unique_id:
        return coordinator.client.async_recue(data.playlist_unique_id, data.item_unique_id)
    coordinator.add_message(MESSAGE_CUE_WHILE_PLAYING, "cue")
    return None


@dataclass(frozen=True, kw_only=True)
class OnTheAirVideoButtonDescription(ButtonEntityDescription):
    """Describes an OnTheAir Video button."""

    press_fn: Callable[[OnTheAirVideoCoordinator], Awaitable[None] | None]


BUTTONS: tuple[OnTheAirVideoButtonDescription, ...] = (
    OnTheAirVideoButtonDescription(
        key="cue",
        translation_key="cue",
        press_fn=_cue,
    ),
    # Leave a live item; OnTheAir Video refuses it when no live item plays.
    OnTheAirVideoButtonDescription(
        key="skip_to_next_live",
        translation_key="skip_to_next_live",
        press_fn=lambda coordinator: coordinator.client.async_skip_next(live_only=True),
    ),
    # The space bar of the playout Mac (in a cue-mode playlist: start the
    # cued clip). Off by default: it starts playback.
    OnTheAirVideoButtonDescription(
        key="cue_trigger",
        translation_key="space_bar",
        entity_registry_enabled_default=False,
        press_fn=lambda coordinator: coordinator.client.async_space_bar(),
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
        command = self.entity_description.press_fn(self.coordinator)
        if command is not None:
            await self._async_command(self.entity_description.key, command)
