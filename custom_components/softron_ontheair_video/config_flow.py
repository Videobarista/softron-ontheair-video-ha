"""Config flow for Softron OnTheAir Video."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoClient,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
    async_is_local_host,
)
from .const import (
    CONF_COMPUTER_NAME,
    CONF_FPS,
    CONF_SERVER_NAME,
    CONF_THUMBNAIL,
    CONF_USE_HTTPS,
    CONF_USE_WEBSOCKET,
    CONF_VERIFY_SSL,
    DEFAULT_FPS,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
)

_PORT = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))


def _old_address_gone(entry: ConfigEntry) -> bool:
    """Return True when an entry's own address does not answer any more."""
    if entry.state is not ConfigEntryState.LOADED:
        return True
    data = entry.runtime_data.data
    return data is None or not data.available


def _connection_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    """Return the host/port/TLS part of the forms."""
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): _PORT,
            vol.Optional(CONF_USE_HTTPS, default=defaults.get(CONF_USE_HTTPS, False)): bool,
            vol.Optional(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, True)): bool,
        }
    )


def _credentials_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    """Return the optional credential fields."""
    return vol.Schema(
        {
            vol.Optional(
                CONF_USERNAME, description={"suggested_value": defaults.get(CONF_USERNAME)}
            ): str,
            vol.Optional(CONF_PASSWORD): str,
        }
    )


def _user_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    """Return the schema of the manual setup form."""
    return (
        _connection_schema(defaults)
        .extend({vol.Optional(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME)): str})
        .extend(_credentials_schema(defaults).schema)
    )


def _clean_host(host: str) -> str:
    """Strip a pasted URL (scheme, port, path) down to the bare host."""
    host = host.strip()
    if "://" in host:
        parsed = urlsplit(host)
        return (parsed.hostname or "").strip()
    host = host.split("/", 1)[0].strip()
    if host.startswith("["):  # [IPv6]:port
        return host[1:].split("]", 1)[0]
    if host.count(":") == 1:  # host:port
        return host.split(":", 1)[0]
    return host


async def _async_validate(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """Return an error key, or None when the settings work."""
    host = data[CONF_HOST]
    if not host or any(ch.isspace() for ch in host):
        return "invalid_host"

    if not await async_is_local_host(host):
        return "not_local"

    client = OnTheAirVideoClient(
        session=async_get_clientsession(hass),
        host=host,
        port=data[CONF_PORT],
        username=data.get(CONF_USERNAME),
        password=data.get(CONF_PASSWORD),
        use_https=data.get(CONF_USE_HTTPS, False),
        verify_ssl=data.get(CONF_VERIFY_SSL, True),
    )
    try:
        await client.async_check_connection()
    except OnTheAirVideoAuthError:
        return "invalid_auth"
    except OnTheAirVideoConnectionError:
        return "cannot_connect"
    except OnTheAirVideoError:
        return "unknown"
    return None


class OnTheAirVideoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._discovered: dict[str, Any] = {}

    # -- manual --------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle a manual setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            data = dict(user_input)
            data[CONF_HOST] = _clean_host(data[CONF_HOST])
            await self.async_set_unique_id(f"{data[CONF_HOST]}:{data[CONF_PORT]}")
            self._abort_if_unique_id_configured()

            error = await _async_validate(self.hass, data)
            if error is None:
                title = data.pop(CONF_NAME, None) or DEFAULT_NAME
                return self.async_create_entry(title=title, data=data)
            errors["base"] = error

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_user_schema({}), user_input or {}),
            errors=errors,
        )

    # -- discovery -----------------------------------------------------

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Handle an instance announced over Bonjour.

        OnTheAir Video announces itself as ``_ontheairvideo_http._tcp`` under
        its "Server Name", with an IPv4 and an IPv6 link-local address; the
        IPv4 address is used, like when adding it by hand.
        """
        ipv4 = [
            address
            for address in (discovery_info.ip_addresses or [discovery_info.ip_address])
            if address.version == 4 and not address.is_link_local
        ]
        if not ipv4:
            return self.async_abort(reason="not_ipv4_address")

        host = str(ipv4[0])
        port = discovery_info.port or DEFAULT_PORT
        await self.async_set_unique_id(f"{host}:{port}")
        self._abort_if_unique_id_configured()

        # Confirm that this really is OnTheAir Video (GET /info) before the
        # user ever sees a discovery card. Never with credentials: nothing is
        # known yet about who answers at this address.
        client = OnTheAirVideoClient(
            session=async_get_clientsession(self.hass), host=host, port=port
        )
        try:
            info: dict[str, Any] | None = await client.async_get_info()
        except OnTheAirVideoAuthError:
            info = None  # a password protected instance is still an instance
        except OnTheAirVideoError:
            return self.async_abort(reason="not_ontheair")
        if info is not None and "ontheair" not in str(
            info.get("application_name", "")
        ).lower().replace(" ", ""):
            return self.async_abort(reason="not_ontheair")

        name = discovery_info.name.split("._", 1)[0] or DEFAULT_NAME
        moved = self._moved_entry(port, name, info)
        if moved is not None:
            # The same instance, back on another address (DHCP): follow it.
            return self.async_update_reload_and_abort(
                moved,
                unique_id=f"{host}:{port}",
                data_updates={CONF_HOST: host},
                reason="already_configured",
            )

        self._discovered = {CONF_HOST: host, CONF_PORT: port, CONF_NAME: name}
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_zeroconf_confirm()

    def _moved_entry(
        self, port: int, server_name: str, info: dict[str, Any] | None
    ) -> ConfigEntry | None:
        """Return the entry this announcement belongs to, if it moved address.

        Recognised by the Bonjour server name it was discovered with, or by the
        computer name from /info, on the same port. Only an entry whose old
        address no longer answers is moved, and only when exactly one fits:
        two Macs with the same names stay two entries.
        """
        computer_name = str(info.get("computer_name") or "") if info else ""
        matches = [
            entry
            for entry in self._async_current_entries(include_ignore=False)
            if entry.data.get(CONF_PORT, DEFAULT_PORT) == port
            and _old_address_gone(entry)
            and (
                entry.data.get(CONF_SERVER_NAME) == server_name
                or (computer_name and entry.data.get(CONF_COMPUTER_NAME) == computer_name)
            )
        ]
        return matches[0] if len(matches) == 1 else None

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user confirm a discovered instance."""
        errors: dict[str, str] = {}

        if user_input is not None:
            data = {
                CONF_HOST: self._discovered[CONF_HOST],
                CONF_PORT: self._discovered[CONF_PORT],
                CONF_SERVER_NAME: self._discovered[CONF_NAME],
                CONF_USE_HTTPS: False,
                CONF_VERIFY_SSL: True,
                **{k: v for k, v in user_input.items() if v},
            }
            error = await _async_validate(self.hass, data)
            if error is None:
                return self.async_create_entry(title=self._discovered[CONF_NAME], data=data)
            errors["base"] = error

        return self.async_show_form(
            step_id="zeroconf_confirm",
            # OnTheAir Video's default user; only used if it asks for a login.
            data_schema=_credentials_schema({CONF_USERNAME: DEFAULT_USERNAME}),
            description_placeholders={
                "name": self._discovered[CONF_NAME],
                "host": self._discovered[CONF_HOST],
                "port": str(self._discovered[CONF_PORT]),
            },
            errors=errors,
        )

    # -- reauth --------------------------------------------------------

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start re-authentication after the credentials were refused."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            data = {**entry.data, **user_input}
            error = await _async_validate(self.hass, data)
            if error is None:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_credentials_schema(entry.data),
            description_placeholders={"name": entry.title},
            errors=errors,
        )

    # -- reconfigure ---------------------------------------------------

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host, port or TLS settings of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            updates = dict(user_input)
            updates[CONF_HOST] = _clean_host(updates[CONF_HOST])
            new_unique_id = f"{updates[CONF_HOST]}:{updates[CONF_PORT]}"

            taken = any(
                other.unique_id == new_unique_id and other.entry_id != entry.entry_id
                for other in self._async_current_entries(include_ignore=False)
            )
            if taken:
                errors["base"] = "already_configured"
            else:
                error = await _async_validate(self.hass, {**entry.data, **updates})
                if error is None:
                    return self.async_update_reload_and_abort(
                        entry, unique_id=new_unique_id, data_updates=updates
                    )
                errors["base"] = error

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _connection_schema(entry.data), user_input or {}
            ),
            errors=errors,
        )

    # -- options -------------------------------------------------------

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OnTheAirVideoOptionsFlow:
        """Return the options flow."""
        return OnTheAirVideoOptionsFlow()


class OnTheAirVideoOptionsFlow(OptionsFlowWithReload):
    """Handle the options; the entry reloads automatically on save."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
                vol.Optional(
                    CONF_USE_WEBSOCKET, default=options.get(CONF_USE_WEBSOCKET, True)
                ): bool,
                vol.Optional(CONF_FPS, default=options.get(CONF_FPS, DEFAULT_FPS)): vol.All(
                    vol.Coerce(float), vol.Range(min=1, max=120)
                ),
                vol.Optional(CONF_THUMBNAIL, default=options.get(CONF_THUMBNAIL, True)): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
