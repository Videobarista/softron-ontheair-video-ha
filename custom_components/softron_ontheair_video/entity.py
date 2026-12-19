"""Base entity for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Awaitable
import logging

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import OnTheAirVideoConnectionError, OnTheAirVideoError, OnTheAirVideoPermissionError
from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import OnTheAirVideoCoordinator

_LOGGER = logging.getLogger(__name__)


class OnTheAirVideoEntity(CoordinatorEntity[OnTheAirVideoCoordinator]):
    """Common device info and command handling."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OnTheAirVideoCoordinator, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
            configuration_url=coordinator.client.base_url,
        )

    async def _async_command(self, command: Awaitable[None]) -> None:
        """Run a command and turn a refusal into a clean UI error.

        No traceback ends up in the Home Assistant log: the user gets a short
        message in the frontend, the details go to the debug log.
        """
        self.coordinator.note_command()
        try:
            await command
        except OnTheAirVideoConnectionError as err:
            _LOGGER.debug("Command failed, application unreachable: %s", err)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_unreachable"
            ) from err
        except OnTheAirVideoPermissionError as err:
            _LOGGER.debug("Command not allowed for this user: %s", err)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="permission"
            ) from err
        except OnTheAirVideoError as err:
            _LOGGER.debug("Command refused by OnTheAir Video: %s", err)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_refused"
            ) from err
        await self.coordinator.async_request_refresh()
