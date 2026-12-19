"""Setup, offline behaviour and entity tests for Softron OnTheAir Video."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.softron_ontheair_video.api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
)
from custom_components.softron_ontheair_video.const import CONF_USE_WEBSOCKET
from custom_components.softron_ontheair_video.diagnostics import async_get_config_entry_diagnostics
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.camera import async_get_image
from homeassistant.components.media_player import (
    DOMAIN as MP_DOMAIN,
    SERVICE_MEDIA_NEXT_TRACK,
    SERVICE_MEDIA_PAUSE,
    SERVICE_MEDIA_PLAY,
)
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

MEDIA_PLAYER = "media_player.ontheair_video"
CLIP_SENSOR = "sensor.ontheair_video_current_clip"
PLAYLIST_SENSOR = "sensor.ontheair_video_playlist"
CLIP_ENDS_SENSOR = "sensor.ontheair_video_clip_ends"
ON_AIR = "binary_sensor.ontheair_video_on_air"
NEXT_LIVE_BUTTON = "button.ontheair_video_skip_to_next_live"
PREVIEW = "camera.ontheair_video_output_preview"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_setup_and_states(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A running instance becomes a playing media player with sensors."""
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    player = hass.states.get(MEDIA_PLAYER)
    assert player is not None
    assert player.state == "playing"
    assert player.attributes["media_title"] == "Opening titles"
    assert player.attributes["media_playlist"] == "Evening show"
    assert player.attributes["media_duration"] == 60
    assert player.attributes["next_clip"] == "Bumper 03"
    assert player.attributes["entity_picture"] is not None

    assert hass.states.get(CLIP_SENSOR).state == "Opening titles"
    assert hass.states.get(PLAYLIST_SENSOR).state == "Evening show"
    assert hass.states.get(CLIP_ENDS_SENSOR).state not in ("unknown", STATE_UNAVAILABLE)
    assert hass.states.get(ON_AIR).state == STATE_ON
    assert hass.states.get(PREVIEW) is not None


async def test_setup_while_offline(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Quit software must not fail the setup: player off, rest unavailable."""
    mock_client.async_get_playback.side_effect = OnTheAirVideoConnectionError("refused")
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
    mock_client.async_get_playback.side_effect = OnTheAirVideoConnectionError("refused")
    await _setup(hass, mock_config_entry)
    assert hass.states.get(MEDIA_PLAYER).state == STATE_OFF

    mock_client.async_get_playback.side_effect = None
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

    mock_client.async_get_playback.side_effect = OnTheAirVideoConnectionError("refused")
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get(MEDIA_PLAYER).state == STATE_OFF
    assert hass.states.get(ON_AIR).state == STATE_UNAVAILABLE


async def test_refused_credentials_start_reauth(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Refused credentials stop the setup and ask for new ones."""
    mock_client.async_get_playback.side_effect = OnTheAirVideoAuthError("nope")
    await _setup(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert any(flow["context"]["source"] == SOURCE_REAUTH for flow in flows)


async def test_media_player_commands(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Transport controls reach the client."""
    await _setup(hass, mock_config_entry)

    for service, method in (
        (SERVICE_MEDIA_PLAY, mock_client.async_play),
        (SERVICE_MEDIA_PAUSE, mock_client.async_pause),
        (SERVICE_MEDIA_NEXT_TRACK, mock_client.async_skip_next),
    ):
        await hass.services.async_call(
            MP_DOMAIN, service, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
        )
        method.assert_awaited()


@pytest.mark.parametrize(
    ("side_effect", "message_key"),
    [
        (OnTheAirVideoError("HTTP 409"), "command_refused"),
        (OnTheAirVideoConnectionError("gone"), "command_unreachable"),
    ],
)
async def test_refused_command_is_a_clean_error(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    side_effect: Exception,
    message_key: str,
) -> None:
    """A refused command shows a translated error instead of a traceback."""
    await _setup(hass, mock_config_entry)
    mock_client.async_play.side_effect = side_effect

    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            MP_DOMAIN, SERVICE_MEDIA_PLAY, {ATTR_ENTITY_ID: MEDIA_PLAYER}, blocking=True
        )
    assert err.value.translation_key == message_key


async def test_skip_to_next_live_button(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The button skips to the next live item only."""
    await _setup(hass, mock_config_entry)
    await hass.services.async_call(
        BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: NEXT_LIVE_BUTTON}, blocking=True
    )
    mock_client.async_skip_next.assert_awaited_once_with(live_only=True)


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
    """Diagnostics keep the payload shape but not paths, URLs or credentials."""
    mock_client.async_get_current_item.return_value = {
        "name": "Opening titles",
        "url": "/Volumes/Media/Promo/opening.mov",
        "source": "file:///Volumes/Media/Promo/opening.mov",
        "elapsed_time_timecode": "00:00:12:10",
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
    assert "192.168.1.50" not in dumped
    assert diagnostics["raw"]["current_item"]["name"] == "Opening titles"
    assert diagnostics["parsed"]["title"] == "Opening titles"
