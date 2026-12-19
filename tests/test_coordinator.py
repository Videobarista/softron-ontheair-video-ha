"""Coordinator tests: normalising, recorder friendliness and push merging."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import MagicMock

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.softron_ontheair_video.const import HEARTBEAT_INTERVAL
from custom_components.softron_ontheair_video.coordinator import OnTheAirVideoCoordinator
from homeassistant.core import HomeAssistant


@pytest.fixture
def coordinator(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> OnTheAirVideoCoordinator:
    """Return a coordinator around the mocked client."""
    mock_config_entry.add_to_hass(hass)
    return OnTheAirVideoCoordinator(
        hass, mock_config_entry, mock_client, scan_interval=2, fallback_fps=25.0
    )


async def test_confirmed_field_names(coordinator: OnTheAirVideoCoordinator) -> None:
    """The names from Softron's sample page win over guessed aliases."""
    await coordinator.async_refresh()
    data = coordinator.data
    assert data.title == "Opening titles"
    assert data.remaining == pytest.approx(47.6)
    assert data.elapsed == pytest.approx(12.4)  # 00:00:12:10 at 25 fps
    assert data.duration == pytest.approx(60.0)
    assert data.playlist == "Evening show"
    assert data.next_live == "Studio live"
    assert data.until_next_live == pytest.approx(750.0)


async def test_playing_inferred_from_countdown(
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without a status flag, a remaining time that counts down means playing."""
    mock_client.async_get_playback.return_value = {}
    mock_client.async_get_current_item.return_value = None
    mock_client.async_get_playing.return_value = {
        "item_display_name": "Promo",
        "item_remaining": 30,
    }
    await coordinator.async_refresh()
    assert coordinator.data.is_playing is False

    mock_client.async_get_playing.return_value = {
        "item_display_name": "Promo",
        "item_remaining": 28,
    }
    freezer.tick(timedelta(seconds=2))
    await coordinator.async_refresh()
    assert coordinator.data.is_playing is True


async def test_position_anchor_is_stable_while_playing(
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A clock that advances in step with real time keeps its anchor.

    That is what keeps the media player from writing a new state each poll.
    """
    mock_client.async_get_current_item.return_value = {
        "name": "Clip",
        "elapsed_time": 10.0,
        "duration": 60.0,
    }
    await coordinator.async_refresh()
    anchor = coordinator.data.position_updated_at
    position = coordinator.data.position

    mock_client.async_get_current_item.return_value = {
        "name": "Clip",
        "elapsed_time": 12.1,
        "duration": 60.0,
    }
    freezer.tick(timedelta(seconds=2))
    await coordinator.async_refresh()
    assert coordinator.data.position_updated_at == anchor
    assert coordinator.data.position == position


async def test_position_anchor_moves_on_seek(
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A jump in the clock (seek, cue) re-anchors the position."""
    mock_client.async_get_current_item.return_value = {"name": "Clip", "elapsed_time": 10.0}
    await coordinator.async_refresh()
    anchor = coordinator.data.position_updated_at

    mock_client.async_get_current_item.return_value = {"name": "Clip", "elapsed_time": 40.0}
    freezer.tick(timedelta(seconds=2))
    await coordinator.async_refresh()
    assert coordinator.data.position_updated_at != anchor
    assert coordinator.data.position == pytest.approx(40.0)


async def test_clip_ends_timestamp_is_stable(
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The countdown timestamp does not jitter between polls."""
    await coordinator.async_refresh()
    ends = coordinator.data.clip_ends_at
    assert ends is not None

    mock_client.async_get_playing.return_value = {
        "item_display_name": "Opening titles",
        "item_remaining": 45.3,  # 2.3 s later, 0.3 s of jitter
    }
    freezer.tick(timedelta(seconds=2))
    await coordinator.async_refresh()
    assert coordinator.data.clip_ends_at == ends


async def test_clip_ends_cleared_when_paused(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """A paused clip has no end time."""
    mock_client.async_get_playback.return_value = {"status": "paused"}
    await coordinator.async_refresh()
    assert coordinator.data.is_paused is True
    assert coordinator.data.is_playing is False
    assert coordinator.data.clip_ends_at is None


async def test_hostile_strings_are_bounded(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """Huge or control-character strings are cut down before reaching HA."""
    mock_client.async_get_playing.return_value = {
        "item_display_name": "A\x00\x1b[31m" + "x" * 5000,
        "item_remaining": 10,
    }
    await coordinator.async_refresh()
    title = coordinator.data.title
    assert title is not None
    assert len(title) <= 500
    assert "\x00" not in title
    assert "\x1b" not in title


async def test_push_switches_to_heartbeat(
    coordinator: OnTheAirVideoCoordinator,
) -> None:
    """While push works, polling slows down; it speeds up again after."""
    assert coordinator.update_interval == timedelta(seconds=2)
    coordinator.set_push_active(True)
    assert coordinator.update_interval == timedelta(seconds=HEARTBEAT_INTERVAL)
    coordinator.set_push_active(False)
    assert coordinator.update_interval == timedelta(seconds=2)


async def test_push_drop_polls_at_once(
    hass: HomeAssistant,
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
) -> None:
    """When push drops, a poll runs at once instead of after the heartbeat."""
    await coordinator.async_refresh()
    coordinator.set_push_active(True)
    calls = mock_client.async_get_playback.await_count

    coordinator.set_push_active(False, refresh=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0)
    for _ in range(50):
        if mock_client.async_get_playback.await_count > calls:
            break
        await asyncio.sleep(0.05)
    assert mock_client.async_get_playback.await_count > calls
    await coordinator.async_shutdown()


async def test_push_merges_partial_updates(
    coordinator: OnTheAirVideoCoordinator,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Partial push messages are merged, never replace earlier fields."""
    await coordinator.async_refresh()
    coordinator.handle_push({"item_display_name": "Breaking news", "item_remaining": 120})
    assert coordinator.data.title == "Breaking news"

    freezer.tick(timedelta(seconds=2))
    coordinator.handle_push({"item_remaining": 118})
    assert coordinator.data.title == "Breaking news"
    assert coordinator.data.remaining == pytest.approx(118)


async def test_push_throttles_clock_only_messages(
    coordinator: OnTheAirVideoCoordinator,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Per-frame clock messages do not refresh the entities every frame."""
    await coordinator.async_refresh()
    calls: list[object] = []
    coordinator.async_add_listener(lambda: calls.append(coordinator.data))

    coordinator.handle_push({"item_display_name": "Live", "item_remaining": 100})
    first = len(calls)
    assert first == 1  # new clip: published at once

    for step in range(1, 10):  # nine frames within a second
        freezer.tick(timedelta(milliseconds=40))
        coordinator.handle_push({"item_remaining": 100 - step * 0.04})
    assert len(calls) == first

    freezer.tick(timedelta(seconds=1))
    coordinator.handle_push({"item_remaining": 98.5})
    assert len(calls) == first + 1
