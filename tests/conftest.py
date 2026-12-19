"""Fixtures for the Softron OnTheAir Video tests.

The payloads follow Softron's REST API documentation and what a real
OnTheAir Video 4.5 instance sends.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.softron_ontheair_video.api import OnTheAirVideoError
from custom_components.softron_ontheair_video.const import (
    CONF_USE_HTTPS,
    CONF_USE_WEBSOCKET,
    CONF_VERIFY_SSL,
    DOMAIN,
)

HOST = "192.168.1.50"
PORT = 8081

# GET /playback/playing while a playlist plays.
PLAYING: dict[str, Any] = {
    "current_date_time": "2026-12-19 19:56:46",
    "is_playing": True,
    "is_paused": False,
    "is_locked": False,
    "live_subtitling": False,
    "playback_status": "Playing",
    "item_display_name": "Opening titles",
    "item_unique_id": "ITEM-1",
    "item_duration": 60.0,
    "item_elapsed": 12.4,
    "item_remaining": 47.6,
    "playlist_display_name": "Evening show",
    "playlist_unique_id": "PL-1",
    "playlist_remaining": 600.0,
    "next_live_display_name": "Studio live",
    "remaining_time_until_next_live": 750.0,
}
# GET /playback/playing while nothing plays.
STOPPED: dict[str, Any] = {
    "current_date_time": "2026-12-19 19:56:46",
    "is_playing": False,
    "is_paused": False,
    "is_locked": False,
    "live_subtitling": False,
    "playback_status": "Stopped",
}
# A WebSocket message as OnTheAir Video sends it.
PUSH: dict[str, Any] = {
    "event": "playback_timing_changed",
    "path": "/Volumes/Playout/opening.mov",
    "playback_status": "Playing",
    "item_name": "Opening titles",
    "item_display_name": "Opening titles",
    "item_unique_id": "ITEM-1",
    "playlist_unique_id": "PL-1",
    "item_duration": 60.0,
    "item_elapsed_time": 19.5,
    "item_remaining_time": 40.5,
}
PLAYLIST: dict[str, Any] = {
    "unique_id": "PL-1",
    "name": "Evening show",
    "loop": False,
    "chain": True,
    "cue": False,
    "shuffle": False,
    "enable_clocked_items": True,
    "is_front": True,
    "has_on_air_item": True,
    "player_description": "Virtual Output (1080i 50)",
    "total_items": 6,
    "duration": 600.0,
}
ITEMS: list[dict[str, Any]] = [
    {"unique_id": "ITEM-0", "name": "Leader", "clip_type": 0},
    {"unique_id": "ITEM-1", "name": "Opening titles", "clip_type": 0, "frames_per_second": 25},
    {"unique_id": "COMMENT", "name": "Part two", "clip_type": 3},
    {"unique_id": "ITEM-X", "name": "Skipped clip", "clip_type": 0, "is_disabled": True},
    {"unique_id": "ITEM-2", "name": "Bumper 03", "clip_type": 0},
    {"unique_id": "LIVE-1", "name": "Studio live", "clip_type": 4},
]
INFO: dict[str, Any] = {
    "application_name": "OnTheAir Video",
    "application_version": "4.5.7",
    "application_build_number": "405070",
    "computer_name": "Playout Mac",
    "name": "OTAV",
    "requires_authentication": False,
}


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
    client.ssl_option = True
    client.has_credentials = False
    client.access_level = None
    client.token_params = MagicMock(return_value={})
    client.invalidate_token = MagicMock()
    client.async_login = AsyncMock()

    async def get_playlist(playlist: str | int) -> dict[str, Any]:
        if playlist in ("PL-1", 0):
            return dict(PLAYLIST)
        raise OnTheAirVideoError("HTTP 404 on /playlists")

    client.async_get_playing = AsyncMock(return_value=dict(PLAYING))
    client.async_get_info = AsyncMock(return_value=dict(INFO))
    client.async_get_playlist = AsyncMock(side_effect=get_playlist)
    client.async_get_playlists = AsyncMock(
        return_value=[{"unique_id": "PL-1", "name": "Evening show"}]
    )
    client.async_get_playlist_items = AsyncMock(return_value=[dict(i) for i in ITEMS])
    client.async_get_thumbnail = AsyncMock(return_value=(b"\xff\xd8\xff\xe0jpeg", "image/jpeg"))
    client.async_check_connection = AsyncMock(return_value=dict(PLAYING))
    client.async_probe = AsyncMock(return_value=True)
    for name in (
        "async_play",
        "async_resume",
        "async_pause",
        "async_stop",
        "async_skip_next",
        "async_skip_previous",
        "async_space_bar",
        "async_cue",
        "async_recue",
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
