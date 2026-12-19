"""The Softron OnTheAir Video integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import OnTheAirVideoClient, async_is_local_host
from .const import (
    CONF_FPS,
    CONF_USE_HTTPS,
    CONF_USE_WEBSOCKET,
    CONF_VERIFY_SSL,
    DEFAULT_FPS,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
)
from .coordinator import OnTheAirVideoCoordinator
from .websocket import OnTheAirVideoWebSocket

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.MEDIA_PLAYER,
    Platform.SENSOR,
]

type OnTheAirVideoConfigEntry = ConfigEntry[OnTheAirVideoCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: OnTheAirVideoConfigEntry) -> bool:
    """Set up Softron OnTheAir Video from a config entry."""
    options = entry.options
    host: str = entry.data[CONF_HOST]

    client = OnTheAirVideoClient(
        session=async_get_clientsession(hass),
        host=host,
        port=entry.data.get(CONF_PORT, DEFAULT_PORT),
        username=entry.data.get(CONF_USERNAME),
        password=entry.data.get(CONF_PASSWORD),
        use_https=entry.data.get(CONF_USE_HTTPS, False),
        verify_ssl=entry.data.get(CONF_VERIFY_SSL, True),
    )

    coordinator = OnTheAirVideoCoordinator(
        hass,
        entry,
        client,
        scan_interval=int(options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        fallback_fps=float(options.get(CONF_FPS, DEFAULT_FPS)),
    )

    coordinator.host_is_local = await async_is_local_host(host)
    if not coordinator.host_is_local:
        _LOGGER.warning(
            "OnTheAir Video host %s is not a local network address. This "
            "integration is meant for a local network only; do not expose the "
            "OnTheAir Video REST API to the internet",
            host,
        )

    # Software that is quit, or a Mac that is off, must not make the setup
    # fail: the media player reports "off" and the entry keeps retrying in the
    # background. Only refused credentials stop the setup, so the user gets a
    # re-authentication prompt.
    await coordinator.async_refresh()
    if isinstance(coordinator.last_exception, ConfigEntryAuthFailed):
        raise coordinator.last_exception

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if options.get(CONF_USE_WEBSOCKET, True):
        listener = OnTheAirVideoWebSocket(hass, coordinator)
        entry.async_create_background_task(hass, listener.run(), name=f"OnTheAir Video push {host}")

    return True


async def async_unload_entry(hass: HomeAssistant, entry: OnTheAirVideoConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
