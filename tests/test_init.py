"""Setup, offline behaviour and entity tests for Softron OnTheAir Video."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.softron_ontheair_video.api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
    OnTheAirVideoPermissionError,
    OnTheAirVideoRefusedError,
)
from custom_components.softron_ontheair_video.const import CONF_USE_WEBSOCKET, DOMAIN, EVENT_MESSAGE
from custom_components.softron_ontheair_video.diagnostics import async_get_config_entry_diagnostics
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.camera import async_get_image
from homeassistant.components.media_player import (
    DOMAIN as MP_DOMAIN,
    SERVICE_MEDIA_NEXT_TRACK,
    SERVICE_MEDIA_PAUSE,
    SERVICE_MEDIA_PLAY,
    SERVICE_MEDIA_PREVIOUS_TRACK,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir

from .conftest import STOPPED

MEDIA_PLAYER = "media_player.ontheair_video"
CLIP_SENSOR = "sensor.ontheair_video_current_clip"
PLAYLIST_SENSOR = "sensor.ontheair_video_playlist"
NEXT_CLIP_SENSOR = "sensor.ontheair_video_next_clip"
CLIP_ENDS_SENSOR = "sensor.ontheair_video_clip_ends"
PLAYLIST_ENDS_SENSOR = "sensor.ontheair_video_playlist_ends"
TIMECODE_SENSOR = "sensor.ontheair_video_timecode"
ON_AIR = "binary_sensor.ontheair_video_on_air"
LOOP = "binary_sensor.ontheair_video_loop"
CHAIN = "binary_sensor.ontheair_video_chain"
CUE_MODE = "binary_sensor.ontheair_video_cue_mode"
TIME_MARKERS = "switch.ontheair_video_time_markers"
CUE_BUTTON = "button.ontheair_video_cue"
LAST_MESSAGE = "sensor.ontheair_video_last_message"
NEXT_LIVE_BUTTON = "button.ontheair_video_skip_to_next_live"
PREVIEW = "camera.ontheair_video_output_preview"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, enable: tuple[str, ...] = ()) -> None:
    """Set up the entry; ``enable`` lists unique id suffixes of entities to switch on."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    registry = er.async_get(hass)
    object_ids = {
        "time_markers": "ontheair_video_time_markers",
        "cue_trigger": "ontheair_video_space_bar",
    }
    for suffix in enable:
        domain = "switch" if suffix == "time_markers" else "button"
        registry.async_get_or_create(
            domain,
            DOMAIN,
            f"{entry.entry_id}_{suffix}",
            config_entry=entry,
            suggested_object_id=object_ids[suffix],
            disabled_by=None,
        )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_setup_and_states(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A playing instance becomes a playing media player with its playlist."""
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    player = hass.states.get(MEDIA_PLAYER)
    assert player.state == "playing"
    assert player.attributes["media_title"] == "Opening titles"
    assert player.attributes["media_playlist"] == "Evening show"
    assert player.attributes["media_duration"] == 60
    assert player.attributes["chain"] is True
    assert player.attributes["entity_picture"] is not None

    assert hass.states.get(CLIP_SENSOR).state == "Opening titles"
    assert hass.states.get(PLAYLIST_SENSOR).state == "Evening show"
    # The next clip skips the comment and the disabled clip.
    assert hass.states.get(NEXT_CLIP_SENSOR).state == "Bumper 03"
    assert hass.states.get(CLIP_ENDS_SENSOR).state not in ("unknown", STATE_UNAVAILABLE)
    assert hass.states.get(PLAYLIST_ENDS_SENSOR).state not in ("unknown", STATE_UNAVAILABLE)
    assert hass.states.get(ON_AIR).state == STATE_ON
    assert hass.states.get(LOOP).state == STATE_OFF
    assert hass.states.get(CHAIN).state == STATE_ON
    assert hass.states.get(CUE_MODE).state == STATE_OFF
    assert hass.states.get(LOOP).attributes["playlist"] == "Evening show"
    assert hass.states.get(TIME_MARKERS) is None  # niche: off by default
    assert hass.states.get(CUE_BUTTON) is not None
    assert hass.states.get(LAST_MESSAGE).state == "OK"
    assert hass.states.get("sensor.ontheair_video_video_output").state == (
        "Virtual Output (1080i 50)"
    )
    assert hass.states.get(PREVIEW) is not None
    # Running clocks are off by default (recorder).
    assert hass.states.get(TIMECODE_SENSOR) is None


async def test_device_gets_version_from_info(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The device shows the application and version from /info."""
    await _setup(hass, mock_config_entry)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)
    assert len(devices) == 1
    device = devices[0]
    assert device.model == "OnTheAir Video"
    assert device.sw_version == "4.5.7 (405070)"


async def test_stopped_shows_front_playlist(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """With nothing on air the playlist properties of the front playlist show."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    await _setup(hass, mock_config_entry)

    assert hass.states.get(MEDIA_PLAYER).state == "idle"
    assert hass.states.get(ON_AIR).state == STATE_OFF
    assert hass.states.get(CLIP_SENSOR).state == "unknown"
    assert hass.states.get(NEXT_CLIP_SENSOR).state == "unknown"
    assert hass.states.get(CLIP_ENDS_SENSOR).state == "unknown"
    assert hass.states.get(CHAIN).state == STATE_ON
    assert hass.states.get(CHAIN).attributes["playlist_on_air"] is False
    mock_client.async_get_playlist.assert_any_await("PL-1")


async def test_setup_while_offline(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Quit software must not fail the setup: player off, rest unavailable."""
    mock_client.async_get_playing.side_effect = OnTheAirVideoConnectionError("refused")
    await _setup(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(MEDIA_PLAYER).state == STATE_OFF
    assert hass.states.get(CLIP_SENSOR).state == STATE_UNAVAILABLE
    assert hass.states.get(ON_AIR).state == STATE_UNAVAILABLE


async def test_recovers_when_software_starts(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The entry picks the instance up as soon as it answers again."""
    mock_client.async_get_playing.side_effect = OnTheAirVideoConnectionError("refused")
    await _setup(hass, mock_config_entry)
    assert hass.states.get(MEDIA_PLAYER).state == STATE_OFF

    mock_client.async_get_playing.side_effect = None
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get(MEDIA_PLAYER).state == "playing"
    assert hass.states.get(CLIP_SENSOR).state == "Opening titles"


async def test_goes_off_when_software_quits(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Quitting OnTheAir Video turns the player off instead of erroring."""
    await _setup(hass, mock_config_entry)
    assert hass.states.get(MEDIA_PLAYER).state == "playing"

    mock_client.async_get_playing.side_effect = OnTheAirVideoConnectionError("refused")
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get(MEDIA_PLAYER).state == STATE_OFF
    assert hass.states.get(ON_AIR).state == STATE_UNAVAILABLE


async def test_quitting_is_logged_as_info_not_error(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Quit software is normal use: one info line, no error, one line when back."""
    await _setup(hass, mock_config_entry)
    caplog.clear()

    mock_client.async_get_playing.side_effect = OnTheAirVideoConnectionError("refused")
    for _ in range(3):
        freezer.tick(timedelta(seconds=5))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    mock_client.async_get_playing.side_effect = None
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    ours = [r for r in caplog.records if "softron_ontheair_video" in r.name]
    relevant = [
        r for r in caplog.records if r.name.startswith(("custom_components", "homeassistant"))
    ]
    assert not [r for r in relevant if r.levelname in ("ERROR", "WARNING")]
    infos = [r.getMessage() for r in ours if r.levelname == "INFO"]
    assert len(infos) == 2
    assert infos[0].startswith("OnTheAir Video is not reachable")
    assert infos[1] == "OnTheAir Video is reachable again"
    # Logs get shared: the address of the Mac stays out of them.
    assert not [r for r in ours if "192.168.1.50" in r.getMessage()]
    assert hass.states.get(MEDIA_PLAYER).state == "playing"


async def test_refused_credentials_start_reauth(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Refused credentials stop the setup and ask for new ones."""
    mock_client.async_get_playing.side_effect = OnTheAirVideoAuthError("nope")
    await _setup(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(flow["context"]["source"] == SOURCE_REAUTH for flow in flows)


async def test_play_resumes_a_paused_clip(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Play on a paused clip resumes it: OnTheAir Video's play would start over."""
    mock_client.async_get_playing.return_value = {
        **mock_client.async_get_playing.return_value,
        "is_playing": False,
        "is_paused": True,
        "playback_status": "Paused",
    }
    await _setup(hass, mock_config_entry)
    assert hass.states.get(MEDIA_PLAYER).state == "paused"

    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PLAY, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_resume.assert_awaited_once()
    mock_client.async_play.assert_not_called()

    # Pause on a paused clip must not toggle it back to playing.
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_pause.assert_not_called()


async def test_play_while_playing_does_not_restart(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Play while playing sends nothing (it would restart the playlist)."""
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PLAY, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_play.assert_not_called()
    mock_client.async_resume.assert_not_called()

    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_pause.assert_awaited_once()

    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_NEXT_TRACK, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_skip_next.assert_awaited_once()


async def test_play_when_stopped_starts_front_playlist(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Play with nothing on air starts the front playlist."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PLAY, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_play.assert_awaited_once()


@pytest.mark.parametrize(
    ("side_effect", "message"),
    [
        (OnTheAirVideoRefusedError("No playlist is open", 422), "No playlist is open"),
        (
            OnTheAirVideoPermissionError("The OnTheAir Video user may not do this", 403),
            "The OnTheAir Video user may not do this",
        ),
        (OnTheAirVideoConnectionError("gone"), "OnTheAir Video is not reachable"),
    ],
)
async def test_refusal_goes_to_last_message_not_the_log(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    side_effect: Exception,
    message: str,
) -> None:
    """Operating feedback lands in the Last message sensor and an event; no error."""
    await _setup(hass, mock_config_entry)
    events = async_capture_events(hass, EVENT_MESSAGE)
    mock_client.async_pause.side_effect = side_effect

    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    await hass.async_block_till_done()

    state = hass.states.get(LAST_MESSAGE)
    assert state.state == message
    assert state.attributes["command"] == "pause"
    assert events[-1].data["message"] == message


async def test_low_access_level_raises_a_repair(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A login that may not control playback gets a repair; it clears itself."""
    mock_client.access_level = 1
    await _setup(hass, mock_config_entry)
    issue_id = f"insufficient_access_level_{mock_config_entry.entry_id}"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders == {"title": mock_config_entry.title, "level": "1"}

    mock_client.access_level = 3
    await mock_config_entry.runtime_data.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None

    mock_client.access_level = 2
    await mock_config_entry.runtime_data.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_no_login_means_no_repair(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Without authentication there is no level and nothing to repair."""
    mock_client.access_level = None
    await _setup(hass, mock_config_entry)
    assert not ir.async_get(hass).issues


async def test_computer_name_is_remembered(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The entry keeps the computer name, so discovery can follow a new address."""
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.data["computer_name"] == "Playout Mac"


async def test_last_message_back_to_ok_after_an_accepted_command(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A refusal shows until the next command is accepted, then OK again."""
    await _setup(hass, mock_config_entry)
    mock_client.async_pause.side_effect = OnTheAirVideoRefusedError("Not now", 422)
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(LAST_MESSAGE).state == "Not now"

    mock_client.async_pause.side_effect = None
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    await hass.async_block_till_done()
    state = hass.states.get(LAST_MESSAGE)
    assert state.state == "OK"
    assert "command" not in state.attributes


async def test_runaway_automation_is_slowed_down(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A loop of commands reaches OnTheAir Video at most ten times a second."""
    await _setup(hass, mock_config_entry)
    for _ in range(15):
        await hass.services.async_call(
            MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
        )
    await hass.async_block_till_done()
    assert mock_client.async_pause.await_count == 10
    assert "Too many commands" in hass.states.get(LAST_MESSAGE).state


async def test_device_links_to_the_web_interface(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The device page opens OnTheAir Video's own web interface."""
    await _setup(hass, mock_config_entry)
    device = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)[0]
    assert device.configuration_url.endswith("/web_ui/index.html")


async def test_last_message_stays_available_offline(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """With OnTheAir Video quit, the message about it is still visible."""
    mock_client.async_get_playing.side_effect = OnTheAirVideoConnectionError("refused")
    mock_client.async_play.side_effect = OnTheAirVideoConnectionError("refused")
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PLAY, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(LAST_MESSAGE).state == "OnTheAir Video is not reachable"


async def test_technical_fault_is_raised(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """An unexpected answer is a fault: it is raised (and so logged by HA)."""
    await _setup(hass, mock_config_entry)
    mock_client.async_pause.side_effect = OnTheAirVideoError("HTTP 500 on /playback/pause")

    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            MP_DOMAIN, SERVICE_MEDIA_PAUSE, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
        )
    assert err.value.translation_key == "command_failed"


async def test_cue_when_stopped_cues_the_front_playlist(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Cue with nothing on air puts the first frame ready, without playing."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: CUE_BUTTON}, blocking=True
    )
    mock_client.async_cue.assert_awaited_once()
    mock_client.async_space_bar.assert_not_called()
    mock_client.async_play.assert_not_called()


async def test_cue_when_paused_recues_the_clip(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Cue on a paused clip puts it back on its first frame."""
    mock_client.async_get_playing.return_value = {
        **mock_client.async_get_playing.return_value,
        "is_playing": False,
        "is_paused": True,
        "playback_status": "Pause",
    }
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: CUE_BUTTON}, blocking=True
    )
    mock_client.async_recue.assert_awaited_once_with("PL-1", "ITEM-1")


async def test_cue_while_playing_never_interrupts(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Cue while on air does nothing to the output and says why."""
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: CUE_BUTTON}, blocking=True
    )
    await hass.async_block_till_done()
    mock_client.async_cue.assert_not_called()
    mock_client.async_recue.assert_not_called()
    assert "nothing plays" in hass.states.get(LAST_MESSAGE).state


async def test_space_bar_and_skip_to_next_live(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The space bar (off by default) and skip to next live."""
    await _setup(hass, mock_config_entry, enable=("cue_trigger",))
    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: "button.ontheair_video_space_bar"},
        blocking=True,
    )
    mock_client.async_space_bar.assert_awaited_once()

    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: NEXT_LIVE_BUTTON}, blocking=True
    )
    mock_client.async_skip_next.assert_awaited_once_with(live_only=True)


async def test_previous_clip_and_time_markers_on(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Previous clip and switching time markers on reach OnTheAir Video."""
    await _setup(hass, mock_config_entry, enable=("time_markers",))
    await hass.services.async_call(
        MP_DOMAIN, SERVICE_MEDIA_PREVIOUS_TRACK, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    mock_client.async_skip_previous.assert_awaited_once()
    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: TIME_MARKERS}, blocking=True
    )
    mock_client.async_set_clocked_items.assert_awaited_once_with(True)


async def test_refused_login_during_a_command_is_a_message(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A login refused while sending a command shows in Last message, not the log."""
    await _setup(hass, mock_config_entry)
    mock_client.async_stop.side_effect = OnTheAirVideoAuthError("refused")
    await hass.services.async_call(
        MP_DOMAIN, "media_stop", {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
    )
    assert hass.states.get(LAST_MESSAGE).state == "OnTheAir Video refused the login"


async def test_artwork_is_the_output_preview(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The media player artwork is the preview; none when OnTheAir Video has none."""
    await _setup(hass, mock_config_entry)
    player = hass.data["entity_components"][MP_DOMAIN].get_entity(MEDIA_PLAYER)
    assert await player.async_get_media_image() == (b"\xff\xd8\xff\xe0jpeg", "image/jpeg")
    mock_client.async_get_thumbnail.return_value = None
    assert await player.async_get_media_image() == (None, None)


async def test_time_markers_switch_waits_for_a_known_state(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """With no playlist reported, the switch is unavailable instead of guessing."""
    mock_client.async_get_playing.return_value = dict(STOPPED)
    mock_client.async_get_playlists.return_value = []
    await _setup(hass, mock_config_entry, enable=("time_markers",))
    assert hass.states.get(TIME_MARKERS).state == STATE_UNAVAILABLE


async def test_time_markers_switch(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The switch shows the real state and switches all playlists."""
    await _setup(hass, mock_config_entry, enable=("time_markers",))
    assert hass.states.get(TIME_MARKERS).state == STATE_ON

    await hass.services.async_call(
        SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: TIME_MARKERS}, blocking=True
    )
    mock_client.async_set_clocked_items.assert_awaited_once_with(False)


async def test_retired_buttons_are_removed(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The time marker buttons of 1.0 make way for the switch."""
    mock_config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "button",
        DOMAIN,
        f"{mock_config_entry.entry_id}_enable_time_markers",
        config_entry=mock_config_entry,
    )
    await _setup(hass, mock_config_entry)
    assert registry.async_get(old.entity_id) is None


async def test_output_preview_camera(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The camera serves the output thumbnail."""
    await _setup(hass, mock_config_entry)
    image = await async_get_image(hass, PREVIEW)
    assert image.content == b"\xff\xd8\xff\xe0jpeg"
    assert image.content_type == "image/jpeg"


async def test_no_preview_when_thumbnails_off(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Switching thumbnails off removes the camera and the artwork."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, options={CONF_USE_WEBSOCKET: False, "thumbnail": False}
    )
    await _setup(hass, mock_config_entry)
    assert hass.states.get(PREVIEW) is None
    assert hass.states.get(MEDIA_PLAYER).attributes.get("entity_picture") is None
    mock_client.async_get_thumbnail.assert_not_called()


async def test_unload(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The entry unloads cleanly."""
    await _setup(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_websocket_listener_started_when_enabled(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """With push enabled the listener runs as a background task."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_USE_WEBSOCKET: True})
    with patch(
        "custom_components.softron_ontheair_video.OnTheAirVideoWebSocket.run",
        return_value=None,
    ) as run:
        await _setup(hass, mock_config_entry)
    run.assert_called_once()


async def test_diagnostics_scrub_paths_and_secrets(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Diagnostics keep the payload shape but not paths, names of the Mac or credentials."""
    mock_client.async_get_playing.return_value = {
        **mock_client.async_get_playing.return_value,
        "item_path": "/Volumes/Media/Promo/opening.mov",
        "item_media_url": "file:///Volumes/Media/Promo/opening.mov",
    }
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, "username": "operator", "password": "secret"},
    )
    await _setup(hass, mock_config_entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    dumped = str(diagnostics)
    assert "/Volumes" not in dumped
    assert "secret" not in dumped
    assert "operator" not in dumped
    assert "Playout Mac" not in dumped
    assert "192.168.1.50" not in dumped
    assert diagnostics["raw"]["playback"]["item_display_name"] == "Opening titles"
    assert diagnostics["parsed"]["playlist_info"]["chain"] is True
    assert diagnostics["raw"]["info"]["name"] == "**REDACTED**"
    assert diagnostics["raw"]["playlist"]["name"] == "Evening show"
