"""Config flow tests for Softron OnTheAir Video."""

from __future__ import annotations

from ipaddress import ip_address
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.softron_ontheair_video.api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
)
from custom_components.softron_ontheair_video.config_flow import _clean_host
from custom_components.softron_ontheair_video.const import (
    CONF_COMPUTER_NAME,
    CONF_FPS,
    CONF_SERVER_NAME,
    CONF_THUMBNAIL,
    CONF_USE_HTTPS,
    CONF_USE_WEBSOCKET,
    CONF_VERIFY_SSL,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import HOST, PORT

USER_INPUT = {
    CONF_HOST: HOST,
    CONF_PORT: PORT,
    CONF_NAME: "Playout 1",
    CONF_USE_HTTPS: False,
    CONF_VERIFY_SSL: True,
}


def _zeroconf(host: str = "192.168.1.60", name: str = "OTAV") -> ZeroconfServiceInfo:
    """Return an announcement shaped like OnTheAir Video's own.

    It announces its "Server Name" under its own service type, with an IPv6
    link-local address next to the IPv4 one.
    """
    addresses = [ip_address("fe80::182e:1:2:3"), ip_address(host)]
    if ip_address(host).version == 6:
        addresses = [ip_address(host)]
    return ZeroconfServiceInfo(
        ip_address=addresses[0],
        ip_addresses=addresses,
        hostname="0a1b2c3d-0000-4000-8000-000000000000.local.",
        name=f"{name}._ontheairvideo_http._tcp.local.",
        port=PORT,
        type="_ontheairvideo_http._tcp.local.",
        properties={},
    )


async def test_user_flow_success(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """A working address creates an entry named after the user's choice."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Playout 1"
    assert result["data"][CONF_HOST] == HOST
    assert CONF_NAME not in result["data"]
    assert result["result"].unique_id == f"{HOST}:{PORT}"
    assert len(mock_setup_entry.mock_calls) == 1


async def test_user_flow_strips_pasted_url(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """A pasted URL is reduced to the bare host."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: f"http://{HOST}:8081/api.html"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == HOST


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        (OnTheAirVideoConnectionError("down"), "cannot_connect"),
        (OnTheAirVideoAuthError("nope"), "invalid_auth"),
        (OnTheAirVideoError("odd"), "unknown"),
    ],
)
async def test_user_flow_errors_then_recovers(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    side_effect: Exception,
    error: str,
) -> None:
    """Each failure shows its own error and the user can retry."""
    mock_client.async_check_connection.side_effect = side_effect
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    mock_client.async_check_connection.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_rejects_public_address(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """A public IP is refused before any request is made."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: "8.8.8.8"}
    )
    assert result["errors"] == {"base": "not_local"}
    mock_client.async_check_connection.assert_not_called()


async def test_user_flow_rejects_invalid_host(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """A host with spaces is refused."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: "my mac"}
    )
    assert result["errors"] == {"base": "invalid_host"}


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The same address and port cannot be added twice."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_zeroconf_flow_success(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """A verified Bonjour discovery is offered and can be confirmed."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    # Checked without credentials: nothing is known yet about this address.
    mock_client.async_get_info.assert_awaited_once()
    mock_client.async_login.assert_not_called()
    # OnTheAir Video's default user is filled in, the password is left empty.
    fields = {str(key): key for key in result["data_schema"].schema}
    assert fields["username"].description == {"suggested_value": "user1"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "OTAV"
    # The IPv4 address is used even though IPv6 link-local is announced first.
    assert result["data"][CONF_HOST] == "192.168.1.60"
    assert result["data"][CONF_SERVER_NAME] == "OTAV"
    assert CONF_USERNAME not in result["data"]


async def test_zeroconf_confirm_with_credentials(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """A password protected instance asks for credentials on the card."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    mock_client.async_check_connection.side_effect = OnTheAirVideoAuthError("nope")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "invalid_auth"}

    mock_client.async_check_connection.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "operator", CONF_PASSWORD: "secret"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_USERNAME] == "operator"


async def test_zeroconf_not_ontheair(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """A device that does not answer like OnTheAir Video never reaches the user."""
    mock_client.async_get_info.return_value = {"application_name": "Something else"}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ontheair"


async def test_zeroconf_not_answering(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """An announcement that does not answer /info is dropped."""
    mock_client.async_get_info.side_effect = OnTheAirVideoConnectionError("down")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ontheair"


async def test_zeroconf_password_protected(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """An instance that wants a login for /info is still offered."""
    mock_client.async_get_info.side_effect = OnTheAirVideoAuthError("login first")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["step_id"] == "zeroconf_confirm"


def _entry_elsewhere(**data: object) -> MockConfigEntry:
    """Return an entry for this instance on its old address."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="OTAV",
        unique_id=f"192.168.1.40:{PORT}",
        data={CONF_HOST: "192.168.1.40", CONF_PORT: PORT, **data},
    )


@pytest.mark.parametrize(
    "known",
    [{CONF_SERVER_NAME: "OTAV"}, {CONF_COMPUTER_NAME: "Playout Mac"}],
    ids=["by_server_name", "by_computer_name"],
)
async def test_zeroconf_follows_a_new_address(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    known: dict[str, str],
) -> None:
    """The same instance on a new IP address updates its entry, no new card."""
    entry = _entry_elsewhere(**known)
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "192.168.1.60"
    assert entry.unique_id == f"192.168.1.60:{PORT}"


async def test_zeroconf_does_not_move_a_reachable_entry(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """An entry whose own address still answers is never moved."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, data={**mock_config_entry.data, CONF_SERVER_NAME: "OTAV"}
    )
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["step_id"] == "zeroconf_confirm"
    assert mock_config_entry.data[CONF_HOST] == HOST


async def test_zeroconf_two_candidates_are_left_alone(
    hass: HomeAssistant, mock_client: MagicMock, mock_setup_entry: AsyncMock
) -> None:
    """Two entries that both fit: nothing is guessed, the card is shown."""
    first = _entry_elsewhere(**{CONF_COMPUTER_NAME: "Playout Mac"})
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"192.168.1.41:{PORT}",
        data={CONF_HOST: "192.168.1.41", CONF_PORT: PORT, CONF_COMPUTER_NAME: "Playout Mac"},
    )
    first.add_to_hass(hass)
    second.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["step_id"] == "zeroconf_confirm"
    assert first.data[CONF_HOST] == "192.168.1.40"


async def test_zeroconf_ignores_ipv6(hass: HomeAssistant, mock_client: MagicMock) -> None:
    """An announcement with only an IPv6 link-local address is ignored."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf(host="fe80::1")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_ipv4_address"
    mock_client.async_get_info.assert_not_called()


async def test_zeroconf_already_configured(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A discovery of a configured instance aborts without probing."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf(host=HOST)
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_client.async_get_info.assert_not_called()


async def test_reauth_flow(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """New credentials are validated and stored."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    mock_client.async_check_connection.side_effect = OnTheAirVideoAuthError("nope")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "operator", CONF_PASSWORD: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    mock_client.async_check_connection.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USERNAME: "operator", CONF_PASSWORD: "right"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_PASSWORD] == "right"


async def test_reconfigure_flow(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The address can be changed; the unique ID follows."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"

    mock_client.async_check_connection.side_effect = OnTheAirVideoConnectionError("down")
    new = {CONF_HOST: "192.168.1.77", CONF_PORT: 8082, CONF_USE_HTTPS: False}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["errors"] == {"base": "cannot_connect"}

    mock_client.async_check_connection.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_HOST] == "192.168.1.77"
    assert mock_config_entry.unique_id == "192.168.1.77:8082"


async def test_reconfigure_to_taken_address(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Moving onto an address another entry uses is refused."""
    mock_config_entry.add_to_hass(hass)
    other = MockConfigEntry(
        domain=DOMAIN, unique_id="192.168.1.77:8081", data={CONF_HOST: "192.168.1.77"}
    )
    other.add_to_hass(hass)

    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.77", CONF_PORT: 8081}
    )
    assert result["errors"] == {"base": "already_configured"}


async def test_options_flow(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_setup_entry: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Options are stored."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["step_id"] == "init"

    options = {
        CONF_SCAN_INTERVAL: 5,
        CONF_USE_WEBSOCKET: False,
        CONF_FPS: 29.97,
        CONF_THUMBNAIL: False,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], options)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == options


@pytest.mark.parametrize(
    ("pasted", "expected"),
    [
        ("192.168.1.50", "192.168.1.50"),
        ("  192.168.1.50  ", "192.168.1.50"),
        ("192.168.1.50:8081", "192.168.1.50"),
        ("http://192.168.1.50:8081/api.html", "192.168.1.50"),
        ("https://playout-mac.local/web_ui/", "playout-mac.local"),
        ("[fd00::5]:8081", "fd00::5"),
        ("fd00::5", "fd00::5"),
        ("playout-mac.local/api.html", "playout-mac.local"),
    ],
)
def test_clean_host(pasted: str, expected: str) -> None:
    """Whatever the user pastes, only the host is kept."""
    assert _clean_host(pasted) == expected
