"""Fixtures for the Softron OnTheAir Video tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.softron_ontheair_video.const import (
    CONF_USE_HTTPS,
    CONF_USE_WEBSOCKET,
    CONF_VERIFY_SSL,
    DOMAIN,
)

HOST = "192.168.1.50"
PORT = 8081

PLAYBACK: dict[str, Any] = {
    "status": "playing",
    "is_playing": True,
    "fps": 25,
    "playlist_unique_id": "PL-1",
    "next_item_display_name": "Bumper 03",
    "next_live_display_name": "Studio live",
    "remaining_time_until_next_live": "00:12:30",
}
# Field names confirmed by Softron's own sample web page.
PLAYING: dict[str, Any] = {"item_display_name": "Opening titles", "item_remaining": 47.6}
CURRENT_ITEM: dict[str, Any] = {
    "name": "Opening titles",
    "elapsed_time_timecode": "00:00:12:10",
    "chained_playback_duration": 60.0,
}
PLAYLISTS: list[dict[str, Any]] = [{"unique_id": "PL-1", "name": "Evening show"}]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading of the custom integration in every test."""


def make_client(host: str = HOST, port: int = PORT) -> MagicMock:
    """Return a mocked OnTheAirVideoClient."""
    client = MagicMock()
    client.host = host
    client.port = port
    client.base_url = f"http://{host}:{port}"
    client.websocket_url = f"ws://{host}:{port}"
    client.headers = {}
    client.ssl_option = True
    client.async_get_playback = AsyncMock(return_value=dict(PLAYBACK))
    client.async_get_playing = AsyncMock(return_value=dict(PLAYING))
    client.async_get_current_item = AsyncMock(return_value=dict(CURRENT_ITEM))
    client.async_get_playlists = AsyncMock(return_value=[dict(p) for p in PLAYLISTS])
    client.async_get_thumbnail = AsyncMock(return_value=(b"\xff\xd8\xff\xe0jpeg", "image/jpeg"))
    client.async_check_connection = AsyncMock(return_value=dict(PLAYBACK))
    client.async_probe = AsyncMock(return_value=True)
    for name in (
        "async_play",
        "async_pause",
        "async_stop",
        "async_skip_next",
        "async_skip_previous",
        "async_set_clocked_items",
    ):
        setattr(client, name, AsyncMock(return_value=None))
    return client


@pytest.fixture
def mock_client() -> Generator[MagicMock]:
    """Patch the client everywhere the integration creates one."""
    client = make_client()
    with (
        patch(
            "custom_components.softron_ontheair_video.OnTheAirVideoClient",
            return_value=client,
        ),
        patch(
            "custom_components.softron_ontheair_video.config_flow.OnTheAirVideoClient",
            return_value=client,
        ),
    ):
        yield client


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Skip the real setup when only the config flow is under test."""
    with patch(
        "custom_components.softron_ontheair_video.async_setup_entry",
        return_value=True,
    ) as mock:
        yield mock


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a config entry with push updates off (polling only)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="OnTheAir Video",
        unique_id=f"{HOST}:{PORT}",
        data={
            "host": HOST,
            "port": PORT,
            CONF_USE_HTTPS: False,
            CONF_VERIFY_SSL: True,
        },
        options={CONF_USE_WEBSOCKET: False},
    )
