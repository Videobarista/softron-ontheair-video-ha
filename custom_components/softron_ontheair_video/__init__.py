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
from homeassistant.helpers import entity_registry as er, issue_registry as ir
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
    DOMAIN,
    ISSUE_ACCESS_LEVEL,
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
    Platform.SWITCH,
]

# Entities of earlier versions that were replaced (unique id suffix, domain).
_RETIRED_ENTITIES = (
    ("enable_time_markers", "button"),  # replaced by the Time markers switch
    ("disable_time_markers", "button"),
)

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
            "%s does not use a local network address. This "
            "integration is meant for a local network only; do not expose the "
            "OnTheAir Video REST API to the internet",
            entry.title,
        )

    # Software that is quit, or a Mac that is off, must not make the setup
    # fail: the media player reports "off" and the entry keeps retrying in the
    # background. Only refused credentials stop the setup, so the user gets a
    # re-authentication prompt.
    await coordinator.async_refresh()
    if isinstance(coordinator.last_exception, ConfigEntryAuthFailed):
        raise coordinator.last_exception

    entry.runtime_data = coordinator
    _remove_retired_entities(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The device exists now; give it the version and model from /info.
    coordinator.apply_device_info()

    if options.get(CONF_USE_WEBSOCKET, True):
        listener = OnTheAirVideoWebSocket(hass, coordinator)
        entry.async_create_background_task(hass, listener.run(), name=f"OnTheAir Video push {host}")

    return True


def _remove_retired_entities(hass: HomeAssistant, entry: OnTheAirVideoConfigEntry) -> None:
    """Remove entities that an earlier version created and this one replaced."""
    registry = er.async_get(hass)
    for suffix, domain in _RETIRED_ENTITIES:
        entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{suffix}")
        if entity_id is not None:
            registry.async_remove(entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: OnTheAirVideoConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: OnTheAirVideoConfigEntry) -> None:
    """Clean up what an entry leaves outside itself when it is deleted."""
    ir.async_delete_issue(hass, DOMAIN, f"{ISSUE_ACCESS_LEVEL}_{entry.entry_id}")
