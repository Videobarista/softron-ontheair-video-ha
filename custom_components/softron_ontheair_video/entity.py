"""Base entity for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Awaitable
import inspect
import logging

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
    OnTheAirVideoRefusedError,
)
from .const import (
    DOMAIN,
    MANUFACTURER,
    MESSAGE_LOGIN,
    MESSAGE_TOO_FAST,
    MESSAGE_UNREACHABLE,
    MODEL,
    WEB_UI_PATH,
)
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
            configuration_url=f"{coordinator.client.base_url}{WEB_UI_PATH}",
        )

    @property
    def available(self) -> bool:
        """Unavailable while OnTheAir Video is not running or unreachable."""
        data = self.coordinator.data
        return super().available and data is not None and data.available

    async def _async_command(self, name: str, command: Awaitable[None]) -> None:
        """Run a command; operating feedback goes to the Last message sensor.

        * OnTheAir Video refusing a command ("nothing is playing", too low an
          access level, the application not running) is operating feedback,
          as in its own web interface: it is shown in the Last message sensor
          and fired as an event, and never logged.
        * Anything unexpected (an unknown endpoint, a server error, a broken
          answer) is a technical fault: it is raised, so Home Assistant shows
          and logs it.
        """
        if not self.coordinator.note_command():
            # Commands arrive faster than anyone presses buttons: most likely
            # an automation in a loop. Skip it rather than flood the Mac.
            if inspect.iscoroutine(command):
                command.close()
            self.coordinator.add_message(MESSAGE_TOO_FAST, name)
            return
        try:
            await command
        except OnTheAirVideoRefusedError as err:
            _LOGGER.debug("%s refused by OnTheAir Video: %s", name, err.reason)
            self.coordinator.add_message(err.reason, name, err.status)
            return
        except OnTheAirVideoConnectionError as err:
            _LOGGER.debug("%s failed, application unreachable: %s", name, err)
            self.coordinator.add_message(MESSAGE_UNREACHABLE, name)
            return
        except OnTheAirVideoAuthError as err:
            _LOGGER.debug("%s failed, login refused: %s", name, err)
            self.coordinator.add_message(MESSAGE_LOGIN, name)
            return
        except OnTheAirVideoError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"command": name, "error": str(err)},
            ) from err
        # Accepted: an earlier refusal no longer applies.
        self.coordinator.clear_message()
        await self.coordinator.async_request_refresh()
