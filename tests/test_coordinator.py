"""Coordinator tests: merging poll and push, stable clocks, next clip."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import timedelta
from unittest.mock import MagicMock

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.softron_ontheair_video.api import OnTheAirVideoError
from custom_components.softron_ontheair_video.const import EVENT_MESSAGE, HEARTBEAT_INTERVAL
from custom_components.softron_ontheair_video.coordinator import (
    OnTheAirVideoCoordinator,
    _next_from_items,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .conftest import ITEMS, PUSH, STOPPED


@pytest.fixture
async def coordinator(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> AsyncGenerator[OnTheAirVideoCoordinator]:
    """Return a coordinator around the mocked client, shut down afterwards."""
    mock_config_entry.add_to_hass(hass)
    coordinator = OnTheAirVideoCoordinator(
        hass, mock_config_entry, mock_client, scan_interval=2, fallback_fps=25.0
    )
    yield coordinator
    await coordinator.async_shutdown()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_documented_fields(coordinator: OnTheAirVideoCoordinator) -> None:
    """The fields of GET /playback/playing are read as documented."""
    await coordinator.async_refresh()
    data = coordinator.data
    assert data.is_playing is True
    assert data.title == "Opening titles"
    assert data.playlist == "Evening show"
    assert data.elapsed == pytest.approx(12.4)
    assert data.remaining == pytest.approx(47.6)
    assert data.duration == pytest.approx(60.0)
    assert data.next_title == "Bumper 03"
    assert data.next_live == "Studio live"
    assert data.fps == 25
    assert data.playlist_info.chain is True
    assert data.playlist_info.time_markers is True


async def test_push_wins_over_an_older_snapshot(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """The situation from a real instance: a 'Stopped' poll, then playback pushes.

    The push names (item_remaining_time, item_elapsed_time) must be understood
    and the newer push must win.
    """
    mock_client.async_get_playing.return_value = dict(STOPPED)
    await coordinator.async_refresh()
    assert coordinator.data.is_playing is False

    coordinator.handle_push(dict(PUSH))
    data = coordinator.data
    assert data.is_playing is True
    assert data.title == "Opening titles"
    assert data.remaining == pytest.approx(40.5)
    assert data.elapsed == pytest.approx(19.5)
    assert data.clip_ends_at is not None
    expected = dt_util.utcnow() + timedelta(seconds=40.5)
    assert abs((data.clip_ends_at - expected).total_seconds()) < 2


async def test_a_fresh_snapshot_does_not_override_push(
    hass: HomeAssistant, coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """While push is active, a poll saying "Stopped" does not flip the status.

    A poll only fills in what push does not carry (like the playlist name).
    """
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    mock_client.async_get_playing.return_value = {**STOPPED, "playlist_display_name": "X"}
    await coordinator.async_refresh()
    assert coordinator.data.is_playing is True
    assert coordinator.data.title == "Opening titles"


async def test_after_a_command_the_poll_shows_its_effect(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """After pause, the snapshot wins: the push stream just goes quiet."""
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    coordinator.note_command()
    mock_client.async_get_playing.return_value = {
        **mock_client.async_get_playing.return_value,
        "is_playing": False,
        "is_paused": True,
        "playback_status": "Pause",
    }
    await coordinator.async_refresh()
    assert coordinator.data.is_paused is True


async def test_each_field_keeps_its_own_time(
    coordinator: OnTheAirVideoCoordinator, freezer: FrozenDateTimeFactory
) -> None:
    """An elapsed time from an earlier message is not treated as new.

    Messages that only carry the remaining time must not move the anchor of an
    elapsed time that arrived seconds before.
    """
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    anchor = coordinator.data.position_updated_at
    for step in range(1, 100):
        freezer.tick(timedelta(milliseconds=40))
        coordinator.handle_push({"item_remaining_time": 40.5 - step * 0.04})
    assert coordinator.data.position_updated_at == anchor


async def test_old_snapshot_is_not_treated_as_fresh(
    coordinator: OnTheAirVideoCoordinator, freezer: FrozenDateTimeFactory
) -> None:
    """A remaining time from a poll 20 s ago keeps its end time.

    Re-using it as if it were measured now is what made "Clip ends" jump
    between 35 and 36 seconds.
    """
    await coordinator.async_refresh()
    ends = coordinator.data.clip_ends_at

    freezer.tick(timedelta(seconds=20))
    rebuilt = coordinator._build(available=True)
    assert rebuilt.clip_ends_at == ends


async def test_clip_ends_is_stable_under_push_jitter(
    coordinator: OnTheAirVideoCoordinator, freezer: FrozenDateTimeFactory
) -> None:
    """Push messages that count down in step do not move the end time."""
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    ends = coordinator.data.clip_ends_at

    for step in range(1, 30):
        freezer.tick(timedelta(milliseconds=40))
        coordinator.handle_push(
            {"item_remaining_time": 40.5 - step * 0.04 + 0.1, "playback_status": "Playing"}
        )
    assert coordinator.data.clip_ends_at == ends


async def test_stopped_clears_the_clip(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """When playback stops, clip, next clip and countdowns go away."""
    await coordinator.async_refresh()
    coordinator.handle_push({"playback_status": "Stopped"})
    data = coordinator.data
    assert data.is_playing is False
    assert data.title is None
    assert data.next_title is None
    assert data.clip_ends_at is None
    assert data.status == "Stopped"


async def test_pause_status(coordinator: OnTheAirVideoCoordinator) -> None:
    """Softron's "Pause" status is a paused clip, with no end time."""
    await coordinator.async_refresh()
    coordinator.handle_push({"playback_status": "Pause"})
    assert coordinator.data.is_paused is True
    assert coordinator.data.is_playing is False
    assert coordinator.data.clip_ends_at is None


async def test_new_clip_triggers_a_resync(
    hass: HomeAssistant, coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """A new clip from push fetches the next clip and playlist right away."""
    await coordinator.async_refresh()
    polls = mock_client.async_get_playing.await_count

    coordinator.handle_push({**PUSH, "item_unique_id": "ITEM-2", "item_display_name": "Bumper"})
    for _ in range(50):
        await asyncio.sleep(0.02)
        if mock_client.async_get_playing.await_count > polls:
            break
    assert mock_client.async_get_playing.await_count > polls


async def test_clock_messages_are_not_published_without_clock_sensors(
    coordinator: OnTheAirVideoCoordinator, freezer: FrozenDateTimeFactory
) -> None:
    """Without elapsed/remaining/timecode sensors, a running clock costs nothing."""
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    updates: list[object] = []
    coordinator.async_add_listener(lambda: updates.append(1))

    for step in range(1, 100):  # four seconds of 25 fps clock messages
        freezer.tick(timedelta(milliseconds=40))
        coordinator.handle_push({"item_remaining_time": 40.5 - step * 0.04})
    assert updates == []


async def test_clock_messages_at_most_once_a_second_with_clock_sensors(
    coordinator: OnTheAirVideoCoordinator, freezer: FrozenDateTimeFactory
) -> None:
    """With a clock sensor enabled, clock updates are capped at 1 per second."""
    coordinator.clock_listeners = 1
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    updates: list[object] = []
    coordinator.async_add_listener(lambda: updates.append(1))

    for step in range(1, 101):  # four seconds of 25 fps clock messages
        freezer.tick(timedelta(milliseconds=40))
        coordinator.handle_push({"item_remaining_time": 40.5 - step * 0.04})
    assert 3 <= len(updates) <= 5


async def test_push_switches_to_heartbeat(coordinator: OnTheAirVideoCoordinator) -> None:
    """While push works, polling slows down; it speeds up again after."""
    assert coordinator.update_interval == timedelta(seconds=2)
    coordinator.set_push_active(True)
    assert coordinator.update_interval == timedelta(seconds=HEARTBEAT_INTERVAL)
    coordinator.set_push_active(False)
    assert coordinator.update_interval == timedelta(seconds=2)


async def test_push_drop_polls_at_once(
    hass: HomeAssistant, coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """When push drops, a poll runs at once instead of after the heartbeat."""
    await coordinator.async_refresh()
    coordinator.set_push_active(True)
    polls = mock_client.async_get_playing.await_count

    coordinator.set_push_active(False, refresh=True)
    for _ in range(50):
        await asyncio.sleep(0.02)
        if mock_client.async_get_playing.await_count > polls:
            break
    assert mock_client.async_get_playing.await_count > polls


async def test_front_playlist_found_when_nothing_plays(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """With nothing on air the front playlist is looked up by index."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    # This OnTheAir Video has no list of playlists: found by number.
    mock_client.async_get_playlists.side_effect = OnTheAirVideoError("HTTP 404")
    front = {"unique_id": "PL-2", "name": "Morning", "loop": True, "is_front": True}

    async def get_playlist(playlist: str | int) -> dict:
        if playlist == 0:
            return {"unique_id": "PL-1", "name": "Evening show", "is_front": False}
        if playlist == 1:
            return front
        raise AssertionError("should stop at the front playlist")

    mock_client.async_get_playlist.side_effect = get_playlist
    await coordinator.async_refresh()
    info = coordinator.data.playlist_info
    assert info.name == "Morning"
    assert info.loop is True
    assert info.playing is False


async def test_hostile_strings_are_bounded(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """Huge or control-character strings are cut down before reaching HA."""
    mock_client.async_get_playing.return_value = {
        **mock_client.async_get_playing.return_value,
        "item_display_name": "A\x00\x1b[31m" + "x" * 5000,
    }
    await coordinator.async_refresh()
    title = coordinator.data.title
    assert len(title) <= 500
    assert "\x00" not in title
    assert "\x1b" not in title


async def test_front_playlist_after_the_first_was_closed(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """Index 0 closed (404): the scan skips the gap and finds the next one."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    # This OnTheAir Video has no list of playlists: found by number.
    mock_client.async_get_playlists.side_effect = OnTheAirVideoError("HTTP 404")
    looked_up: list[object] = []

    async def get_playlist(playlist: str | int) -> dict:
        looked_up.append(playlist)
        if playlist == 2:
            return {"unique_id": "PL-NEW", "name": "New show", "is_front": True}
        raise OnTheAirVideoError("HTTP 404")

    mock_client.async_get_playlist.side_effect = get_playlist
    await coordinator.async_refresh()
    assert coordinator.data.playlist_info.name == "New show"
    assert looked_up == [0, 1, 2]

    # Next time the known front playlist is asked for directly.
    looked_up.clear()
    coordinator.request_playlist_refresh()
    await coordinator.async_refresh()
    assert looked_up[0] == "PL-NEW"


async def test_front_playlist_from_the_playlist_list(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """When OnTheAir Video lists its playlists, those are checked by id."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    mock_client.async_get_playlists.return_value = [{"unique_id": "PL-A"}, {"unique_id": "PL-B"}]

    async def get_playlist(playlist: str | int) -> dict:
        return {"unique_id": playlist, "name": playlist, "is_front": playlist == "PL-B"}

    mock_client.async_get_playlist.side_effect = get_playlist
    await coordinator.async_refresh()
    assert coordinator.data.playlist_info.name == "PL-B"


async def test_no_playlist_open_is_not_rescanned_every_poll(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """With no playlist open, the index scan runs once, then pauses."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    # This OnTheAir Video has no list of playlists: found by number.
    mock_client.async_get_playlists.side_effect = OnTheAirVideoError("HTTP 404")
    mock_client.async_get_playlist.side_effect = OnTheAirVideoError("HTTP 404")
    await coordinator.async_refresh()
    calls = mock_client.async_get_playlist.await_count
    for _ in range(5):
        await coordinator.async_refresh()
    assert mock_client.async_get_playlist.await_count == calls
    assert coordinator.data.playlist_info is None


async def test_no_playlist_open_is_looked_for_again_later(
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A playlist opened after "none open" is found within half a minute."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    # This OnTheAir Video has no list of playlists: found by number.
    mock_client.async_get_playlists.side_effect = OnTheAirVideoError("HTTP 404")
    mock_client.async_get_playlist.side_effect = OnTheAirVideoError("HTTP 404")
    await coordinator.async_refresh()
    assert coordinator.data.playlist_info is None

    async def get_playlist(playlist: str | int) -> dict:
        if playlist == 20:  # many playlists were opened and closed before
            return {"unique_id": "PL-20", "name": "Late show", "is_front": True}
        raise OnTheAirVideoError("HTTP 404")

    mock_client.async_get_playlist.side_effect = get_playlist
    freezer.tick(timedelta(seconds=31))
    await coordinator.async_refresh()
    assert coordinator.data.playlist_info.name == "Late show"


async def test_playlist_on_air_is_remembered_after_stop(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """After a stop the playlist that was on air is shown, without a scan."""
    await coordinator.async_refresh()
    assert coordinator.data.playlist_info.playing is True

    mock_client.async_get_playing.return_value = dict(STOPPED)
    mock_client.async_get_playlist.reset_mock()
    coordinator.request_playlist_refresh()
    await coordinator.async_refresh()
    info = coordinator.data.playlist_info
    assert info.name == "Evening show"
    assert info.playing is False
    assert [call.args[0] for call in mock_client.async_get_playlist.await_args_list] == ["PL-1"]


async def test_shuffle_change_shows_within_seconds_while_pushing(
    hass: HomeAssistant,
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """While push streams (slow heartbeat), loop and shuffle still follow quickly.

    The next clip is worked out again from the list in memory; the clip list is
    not downloaded again for that.
    """
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.data.next_title == "Bumper 03"
    items_reads = mock_client.async_get_playlist_items.await_count

    playlist = await mock_client.async_get_playlist("PL-1")
    mock_client.async_get_playlist.side_effect = None
    mock_client.async_get_playlist.return_value = {**playlist, "shuffle": True}
    freezer.tick(timedelta(seconds=6))
    coordinator.handle_push(dict(PUSH))
    await hass.async_block_till_done(wait_background_tasks=True)

    assert coordinator.data.playlist_info.shuffle is True
    assert coordinator.data.next_title is None  # OnTheAir Video picks at random
    assert mock_client.async_get_playlist_items.await_count == items_reads


async def test_playlist_check_publishes_nothing_when_unchanged(
    hass: HomeAssistant,
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The playlist check is silent unless something really changed (recorder)."""
    await coordinator.async_refresh()
    coordinator.handle_push(dict(PUSH))
    await hass.async_block_till_done(wait_background_tasks=True)
    updates: list[None] = []
    coordinator.async_add_listener(lambda: updates.append(None))
    reads = mock_client.async_get_playlist.await_count

    freezer.tick(timedelta(seconds=6))
    # The clip simply played on for 6 seconds.
    coordinator.handle_push({**PUSH, "item_elapsed_time": 25.5, "item_remaining_time": 34.5})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert mock_client.async_get_playlist.await_count == reads + 1
    assert updates == []


async def test_edited_playlist_is_read_again(
    hass: HomeAssistant,
    coordinator: OnTheAirVideoCoordinator,
    mock_client: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Clips added to the playlist on air change the next clip without waiting."""
    await coordinator.async_refresh()
    playlist = await mock_client.async_get_playlist("PL-1")
    mock_client.async_get_playlist.side_effect = None
    mock_client.async_get_playlist.return_value = {**playlist, "total_items": 7}
    new_items = [dict(i) for i in ITEMS]
    new_items.insert(2, {"unique_id": "ITEM-N", "name": "Breaking news", "clip_type": 0})
    mock_client.async_get_playlist_items.return_value = new_items

    freezer.tick(timedelta(seconds=6))
    await coordinator.async_refresh()
    assert coordinator.data.next_title == "Breaking news"


async def test_accepted_command_clears_the_message(
    hass: HomeAssistant, coordinator: OnTheAirVideoCoordinator
) -> None:
    """clear_message puts the Last message back to OK."""
    coordinator.add_message("Could not skip to next", "skip_to_next_live", 422)
    coordinator.clear_message()
    assert coordinator.last_message is None


async def test_answered_empty_playlist_list_means_no_scan(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """No playlist open and OnTheAir Video says so: one request, no number scan."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    mock_client.async_get_playlists.return_value = []
    await coordinator.async_refresh()
    assert coordinator.data.playlist_info is None
    mock_client.async_get_playlist.assert_not_awaited()


async def test_locked_follows_the_application(
    coordinator: OnTheAirVideoCoordinator, mock_client: MagicMock
) -> None:
    """OnTheAir Video's lock is shown as it reports it."""
    mock_client.async_get_playing.return_value = {
        **mock_client.async_get_playing.return_value,
        "is_locked": True,
    }
    await coordinator.async_refresh()
    assert coordinator.data.is_locked is True


async def test_command_flood_is_capped(coordinator: OnTheAirVideoCoordinator) -> None:
    """Ten commands a second pass; more are skipped until the second is over."""
    assert all(coordinator.note_command() for _ in range(10))
    assert coordinator.note_command() is False


async def test_command_cap_frees_up_after_a_second(
    coordinator: OnTheAirVideoCoordinator, freezer: FrozenDateTimeFactory
) -> None:
    """The cap is a moving window, not a lockout."""
    for _ in range(10):
        coordinator.note_command()
    freezer.tick(timedelta(seconds=1.1))
    assert coordinator.note_command() is True


async def test_add_message_fires_an_event(
    hass: HomeAssistant, coordinator: OnTheAirVideoCoordinator
) -> None:
    """Messages reach automations as an event."""
    events = async_capture_events(hass, EVENT_MESSAGE)
    coordinator.add_message("No playlist is open", "play", 422)
    await hass.async_block_till_done()
    assert coordinator.last_message["message"] == "No playlist is open"
    assert events[0].data["command"] == "play"


def test_next_clip_skips_comments_and_disabled_clips() -> None:
    """The next clip is the next one that will really play."""
    next_title, next_live, fps = _next_from_items(ITEMS, "ITEM-1", loop=False, shuffle=False)
    assert next_title == "Bumper 03"
    assert next_live == "Studio live"
    assert fps == 25


def test_next_clip_at_the_end() -> None:
    """At the end of a playlist there is no next clip, unless it loops."""
    assert _next_from_items(ITEMS, "LIVE-1", loop=False, shuffle=False)[0] is None
    assert _next_from_items(ITEMS, "LIVE-1", loop=True, shuffle=False)[0] == "Leader"


def test_next_clip_play_next_wins() -> None:
    """A clip set as "Play next" is the next clip."""
    items = [dict(item) for item in ITEMS]
    items[0]["is_cued_as_next"] = True
    assert _next_from_items(items, "ITEM-1", loop=False, shuffle=False)[0] == "Leader"


def test_next_clip_unknown_in_shuffle() -> None:
    """In shuffle the next clip is unpredictable, so it is not guessed."""
    assert _next_from_items(ITEMS, "ITEM-1", loop=False, shuffle=True)[0] is None


def test_next_clip_unknown_item() -> None:
    """A clip that is not in the list gives nothing."""
    assert _next_from_items(ITEMS, "GONE", loop=False, shuffle=False) == (None, None, None)
