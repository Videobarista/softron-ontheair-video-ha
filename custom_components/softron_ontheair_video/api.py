"""Async client for the OnTheAir Video REST API (default port 8081).

Follows Softron's REST API documentation (served by the application at
``/api.html``):

* ``GET /playback/playing`` is the playback status of the playing playlist
* ``GET /info`` describes the instance
* ``GET /playlists/{n}`` and ``/playlists/{n}/items`` describe a playlist
* every control is a ``GET`` and answers ``{"success": bool, "error": str}``
* with authentication enabled, ``PUT /authorize`` returns a token that goes
  into the query string of every request

Security notes
--------------
OnTheAir Video runs on a Mac we do not control, so every response is treated
as untrusted input:

* Redirects are never followed, so the token can never travel to another host.
* Every body is read with an explicit byte limit instead of ``read()``.
* The thumbnail is only accepted when it really is an image.
* Only the host configured in the config entry is ever contacted.
* The password is only sent to ``/authorize``, never with other requests.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import ipaddress
import json
import logging
import time
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import ClientSession

from .const import (
    DEFAULT_TIMEOUT,
    MAX_IMAGE_BYTES,
    MAX_ITEMS_JSON_BYTES,
    MAX_JSON_BYTES,
    MAX_PLAYLIST_ITEMS,
    MAX_PLAYLISTS,
)

_LOGGER = logging.getLogger(__name__)

_IMAGE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_LOCAL_SUFFIXES = (".local", ".lan", ".home", ".internal")
_AUTH_STATUSES = (401, 403)
_REASON_BYTES = 65_536


class OnTheAirVideoError(Exception):
    """Generic error talking to OnTheAir Video."""


class OnTheAirVideoConnectionError(OnTheAirVideoError):
    """The application could not be reached."""


class OnTheAirVideoAuthError(OnTheAirVideoError):
    """Authentication failed or is required."""


class OnTheAirVideoRefusedError(OnTheAirVideoError):
    """OnTheAir Video understood the request but did not carry it out.

    This is operating feedback ("nothing is playing", "no playlist open"),
    not a fault: it carries OnTheAir Video's own reason.
    """

    def __init__(self, reason: str, status: int | None = None) -> None:
        """Keep the reason as OnTheAir Video gave it."""
        super().__init__(reason)
        self.reason = reason
        self.status = status


class OnTheAirVideoPermissionError(OnTheAirVideoRefusedError):
    """Logged in, but the user's access level does not allow this request."""


async def async_is_local_host(host: str) -> bool:
    """Return True when ``host`` is a private, loopback or link-local address.

    Host names that are not IP literals are resolved (without blocking the
    event loop). When resolution fails the host is treated as local: a name
    that does not resolve cannot be a public endpoint credentials could leak to.
    """
    candidate = host.strip().strip("[]")
    if not candidate:
        return False

    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        pass
    else:
        return _address_is_local(address)

    if candidate.lower() == "localhost" or candidate.lower().endswith(_LOCAL_SUFFIXES):
        return True

    try:
        infos = await asyncio.get_running_loop().getaddrinfo(candidate, None)
    except OSError as err:
        _LOGGER.debug("Could not resolve the host name (%s); treating it as local", err)
        return True

    resolved = {str(info[4][0]) for info in infos}
    for item in resolved:
        try:
            if not _address_is_local(ipaddress.ip_address(item)):
                return False
        except ValueError:
            _LOGGER.debug("Ignoring an unparsable resolved address")
    return True


def _address_is_local(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True for addresses that only exist inside a local network."""
    if isinstance(address, ipaddress.IPv4Address) and address in _CGNAT:
        # Shared address space, used by VPN overlays such as Tailscale.
        return True
    return bool(
        address.is_private or address.is_loopback or address.is_link_local or address.is_unspecified
    )


def _reason(body: bytes | dict[str, Any]) -> str | None:
    """Return the "error" text of a command response, cleaned and capped."""
    data: Any = body
    if isinstance(body, bytes):
        try:
            data = json.loads(body) if body else None
        except (ValueError, RecursionError):
            text = body.decode("utf-8", "replace").strip()
            data = {"error": text} if text and not text.startswith("<") else None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if not isinstance(error, str):
        return None
    text = "".join(ch for ch in error if ch.isprintable()).strip()
    return text[:200] or None


def _segment(value: str | int) -> str:
    """Return a playlist or item id as one safe URL path segment."""
    return quote(str(value), safe="")


class OnTheAirVideoClient:
    """Talks to one OnTheAir Video instance."""

    def __init__(
        self,
        session: ClientSession,
        host: str,
        port: int = 8081,
        username: str | None = None,
        password: str | None = None,
        use_https: bool = False,
        verify_ssl: bool = True,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialise the client."""
        self._session = session
        self._host = host
        self._port = port
        self._timeout = aiohttp.ClientTimeout(total=timeout, connect=5)
        self._verify_ssl = verify_ssl
        self._use_https = use_https
        self._scheme = "https" if use_https else "http"
        self._username = username or None
        self._password = password or ""
        self._token: str | None = None
        self._auth_lock = asyncio.Lock()
        self.access_level: int | None = None

    @property
    def host(self) -> str:
        """Return the configured host."""
        return self._host

    @property
    def port(self) -> int:
        """Return the configured port."""
        return self._port

    @property
    def base_url(self) -> str:
        """Return the base URL of the instance."""
        host = self._host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"{self._scheme}://{host}:{self._port}"

    @property
    def websocket_url(self) -> str:
        """Return the base WebSocket URL of the instance."""
        scheme = "wss" if self._use_https else "ws"
        return f"{scheme}://{self.base_url.split('://', 1)[1]}"

    @property
    def ssl_option(self) -> bool:
        """Return aiohttp's ``ssl`` argument: False only to accept a self-signed cert."""
        if not self._use_https:
            return True  # Not used for plain HTTP; True is aiohttp's default.
        return self._verify_ssl

    @property
    def has_credentials(self) -> bool:
        """Return True when a username is configured."""
        return self._username is not None

    def url(self, path: str) -> str:
        """Return an absolute URL for ``path``."""
        return f"{self.base_url}/{path.lstrip('/')}"

    # -- authentication ------------------------------------------------

    def token_params(self) -> dict[str, str]:
        """Return the query parameter that carries the token (empty without login).

        Logging in is lazy: only when OnTheAir Video answers 401 or 403. An
        instance without "Require Authentication" never sees the password,
        even when one is configured.
        """
        return {"token": self._token} if self._token else {}

    def invalidate_token(self) -> None:
        """Forget the token, e.g. after OnTheAir Video was restarted."""
        self._token = None

    async def async_login(self) -> None:
        """Log in (again) with the configured credentials."""
        if self._username is None:
            raise OnTheAirVideoAuthError("OnTheAir Video requires a login")
        self.invalidate_token()
        await self._async_authorize()

    async def _async_authorize(self) -> None:
        """Log in with ``PUT /authorize`` and keep the token."""
        async with self._auth_lock:
            if self._token is not None:
                return
            try:
                response = await self._session.put(
                    self.url("/authorize"),
                    json={"username": self._username, "password": self._password},
                    timeout=self._timeout,
                    ssl=self.ssl_option,
                    allow_redirects=False,
                )
            except TimeoutError as err:
                raise OnTheAirVideoConnectionError("Timeout on /authorize") from err
            except aiohttp.ClientError as err:
                raise OnTheAirVideoConnectionError(
                    f"Cannot reach /authorize: {type(err).__name__}"
                ) from err

            try:
                if response.status in _AUTH_STATUSES or 300 <= response.status < 400:
                    raise OnTheAirVideoAuthError(f"Login refused (HTTP {response.status})")
                raw = await self._read_capped(response, MAX_JSON_BYTES, "/authorize")
            finally:
                response.release()

            try:
                data = json.loads(raw) if raw else {}
            except (ValueError, RecursionError) as err:
                raise OnTheAirVideoError("Invalid JSON from /authorize") from err

            token = data.get("token") if isinstance(data, dict) else None
            if not isinstance(token, str) or not token:
                raise OnTheAirVideoAuthError("OnTheAir Video refused the username or password")
            self._token = token
            level = data.get("level")
            self.access_level = level if isinstance(level, int) else None
            _LOGGER.debug("Logged in to OnTheAir Video (access level %s)", self.access_level)

    # -- transport -----------------------------------------------------

    async def _request(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        raise_for_status: bool = True,
        retry_auth: bool = True,
    ) -> aiohttp.ClientResponse:
        """Perform a GET and return the raw response.

        With credentials configured, a refused token (OnTheAir Video was
        restarted) leads to one fresh login and one retry.
        """
        query: dict[str, Any] = dict(params or {})
        query.update(self.token_params())

        try:
            response = await self._session.get(
                self.url(path),
                params=query or None,
                timeout=self._timeout,
                ssl=self.ssl_option,
                # Never follow a redirect: the token would travel along.
                allow_redirects=False,
            )
        except TimeoutError as err:
            raise OnTheAirVideoConnectionError(f"Timeout on {path}") from err
        except aiohttp.ClientError as err:
            raise OnTheAirVideoConnectionError(
                f"Cannot reach {path}: {type(err).__name__}"
            ) from err

        if response.status in _AUTH_STATUSES:
            status = response.status
            response.release()
            if self._username is None:
                raise OnTheAirVideoAuthError(f"OnTheAir Video requires a login (HTTP {status})")
            if retry_auth:
                await self.async_login()
                return await self._request(path, params, raise_for_status, retry_auth=False)
            if status == 403:
                raise OnTheAirVideoPermissionError(f"The user's access level does not allow {path}")
            raise OnTheAirVideoAuthError("OnTheAir Video refused the login token")

        if 300 <= response.status < 400:
            response.release()
            raise OnTheAirVideoError(
                f"{path} redirected (HTTP {response.status}); "
                "redirects are not followed for security reasons"
            )

        if raise_for_status and response.status == 422:
            # "Unprocessable entity": refused, with OnTheAir Video's reason.
            try:
                raw = await self._read_capped(response, _REASON_BYTES, path)
            except (OnTheAirVideoError, TimeoutError, aiohttp.ClientError):
                raw = b""
            finally:
                response.release()
            raise OnTheAirVideoRefusedError(_reason(raw) or "Refused by OnTheAir Video", 422)

        if raise_for_status and response.status >= 400:
            response.release()
            raise OnTheAirVideoError(f"HTTP {response.status} on {path}")

        return response

    async def _read_capped(self, response: aiohttp.ClientResponse, limit: int, path: str) -> bytes:
        """Read at most ``limit`` bytes from ``response``."""
        declared = response.content_length
        if declared is not None and declared > limit:
            raise OnTheAirVideoError(
                f"Response for {path} is {declared} bytes, over the {limit} byte limit"
            )

        chunks: list[bytes] = []
        total = 0
        async for chunk in response.content.iter_chunked(65536):
            total += len(chunk)
            if total > limit:
                raise OnTheAirVideoError(f"Response for {path} exceeds the {limit} byte limit")
            chunks.append(chunk)
        return b"".join(chunks)

    async def _get_json(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        limit: int = MAX_JSON_BYTES,
    ) -> Any:
        """GET ``path`` and decode the JSON body."""
        response = await self._request(path, params)
        try:
            raw = await self._read_capped(response, limit, path)
        except TimeoutError as err:
            raise OnTheAirVideoConnectionError(f"Timeout reading {path}") from err
        except aiohttp.ClientError as err:
            raise OnTheAirVideoConnectionError(
                f"Lost connection reading {path}: {type(err).__name__}"
            ) from err
        finally:
            response.release()

        if not raw:
            raise OnTheAirVideoError(f"Empty response from {path}")

        try:
            return json.loads(raw)
        except ValueError as err:
            raise OnTheAirVideoError(f"Invalid JSON from {path}: {err}") from err
        except RecursionError as err:
            # Nested beyond reason: no real answer looks like this.
            raise OnTheAirVideoError(f"Invalid JSON from {path}: nested too deeply") from err

    async def _command(self, path: str, params: Mapping[str, Any] | None = None) -> None:
        """Fire a control command and check Softron's command response."""
        data = await self._get_json(path, params)
        if isinstance(data, dict) and data.get("success") is False:
            raise OnTheAirVideoRefusedError(_reason(data) or "Refused by OnTheAir Video", 200)
        _LOGGER.debug("Command %s accepted", path)

    # -- reads ---------------------------------------------------------

    async def async_get_info(self) -> dict[str, Any]:
        """Return the description of the instance (``GET /info``)."""
        data = await self._get_json("/info")
        if isinstance(data, dict):
            return data
        raise OnTheAirVideoError("/info is not a JSON object")

    async def async_get_playing(self) -> dict[str, Any]:
        """Return the playback status of the playing playlist."""
        data = await self._get_json("/playback/playing")
        if isinstance(data, dict):
            return data
        raise OnTheAirVideoError("Playback status is not a JSON object")

    async def async_get_playlists(self) -> list[dict[str, Any]] | None:
        """Return the open playlists (``unique_id``, ``name``), None if unknown.

        Not in the API documentation, but used by Softron's own sample pages.
        """
        data = await self._get_json("/playlists")
        if not isinstance(data, list):
            return None
        return [item for item in data[:MAX_PLAYLISTS] if isinstance(item, dict)]

    async def async_get_playlist(self, playlist: str | int) -> dict[str, Any] | None:
        """Return one playlist's properties (loop, chain, cue, ...), without items."""
        data = await self._get_json(f"/playlists/{_segment(playlist)}")
        return data if isinstance(data, dict) else None

    async def async_get_playlist_items(self, playlist: str | int) -> list[dict[str, Any]]:
        """Return the items of one playlist (capped)."""
        data = await self._get_json(
            f"/playlists/{_segment(playlist)}/items", limit=MAX_ITEMS_JSON_BYTES
        )
        if not isinstance(data, list):
            return []
        return [item for item in data[:MAX_PLAYLIST_ITEMS] if isinstance(item, dict)]

    async def async_get_thumbnail(self) -> tuple[bytes, str] | None:
        """Return a snapshot of the video output, if the build offers one."""
        # Softron's sample pages add a timestamp so no cache in between hands
        # back a stale frame.
        response = await self._request(
            "/playback/thumbnail",
            params={"timestamp": str(int(time.time() * 1000))},
            raise_for_status=False,
        )
        try:
            if response.status >= 400:
                return None
            content_type = (response.content_type or "").lower()
            if content_type not in _IMAGE_CONTENT_TYPES:
                _LOGGER.debug("Thumbnail has unexpected type %s", content_type)
                return None
            raw = await self._read_capped(response, MAX_IMAGE_BYTES, "/playback/thumbnail")
        except TimeoutError:
            _LOGGER.debug("Timeout while reading the thumbnail")
            return None
        except aiohttp.ClientError as err:
            _LOGGER.debug("Lost connection reading the thumbnail: %s", type(err).__name__)
            return None
        finally:
            response.release()

        if not raw:
            return None
        return raw, content_type

    # -- controls ------------------------------------------------------

    async def async_play(self) -> None:
        """Start the front playlist from the beginning."""
        await self._command("/playback/play")

    async def async_resume(self) -> None:
        """Resume a paused clip (never restarts anything)."""
        await self._command("/playback/resume")

    async def async_pause(self) -> None:
        """Pause; on a paused clip OnTheAir Video resumes instead (toggle)."""
        await self._command("/playback/pause")

    async def async_stop(self) -> None:
        """Stop playback."""
        await self._command("/playback/stop")

    async def async_skip_next(self, live_only: bool = False) -> None:
        """Skip to the next clip, optionally only when a live item is playing."""
        params = {"live_only": "1"} if live_only else None
        await self._command("/playback/skip_next", params)

    async def async_skip_previous(self) -> None:
        """Skip to the previous clip."""
        await self._command("/playback/skip_previous")

    async def async_space_bar(self) -> None:
        """Press the space bar, as on the playout Mac."""
        await self._command("/playback/cue_trigger")

    async def async_cue(self) -> None:
        """Cue the front playlist: its (selected) clip on its first frame, paused.

        Documented behaviour of a pause while nothing plays; play then really
        starts it. Only call this while nothing plays (pause toggles otherwise).
        """
        await self._command("/playback/pause")

    async def async_recue(self, playlist: str, item: str) -> None:
        """Cue a clip again on its first frame, paused (never plays it)."""
        await self._command(
            f"/playlists/{_segment(playlist)}/items/{_segment(item)}/pause",
            {"position_relative_seconds": "0"},
        )

    async def async_set_clocked_items(self, enabled: bool) -> None:
        """Enable or disable the time markers (clocked items) on all playlists."""
        await self._command("/playback/clocked_items", {"enabled": "1" if enabled else "0"})

    # -- checks --------------------------------------------------------

    async def async_check_connection(self) -> dict[str, Any]:
        """Validate host, port and credentials."""
        return await self.async_get_playing()

    async def async_probe(self) -> bool:
        """Return True when this address really answers like OnTheAir Video.

        Used by discovery, where a false positive must never reach the user.
        """
        try:
            info = await self.async_get_info()
        except OnTheAirVideoAuthError:
            # A password protected instance is still an instance.
            return True
        except OnTheAirVideoError:
            return False
        name = str(info.get("application_name", ""))
        return "ontheair" in name.lower().replace(" ", "")
