"""Async client for the OnTheAir Video REST API (default port 8081).

Security notes
--------------
OnTheAir Video runs on a Mac we do not control, so every response is treated
as untrusted input:

* Redirects are never followed. aiohttp would re-send the Basic auth header
  to whatever host a redirect points at, which would hand the credentials to
  a third party.
* Every body is read with an explicit byte limit instead of ``read()``.
* The thumbnail is only accepted when it really is an image.
* Only the host configured in the config entry is ever contacted.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Mapping
import ipaddress
import json
import logging
import time
from typing import Any

import aiohttp
from aiohttp import ClientSession

from .const import DEFAULT_TIMEOUT, MAX_IMAGE_BYTES, MAX_JSON_BYTES, MAX_PLAYLISTS

_LOGGER = logging.getLogger(__name__)

# Softron documents its control calls as plain GET requests
# (e.g. /playback/skip_next?live_only=1). Older and newer builds have also
# accepted PUT and POST, so a command falls back until one is accepted.
_COMMAND_METHODS = ("GET", "PUT", "POST")
_METHOD_NOT_SUPPORTED = (404, 405, 501)

_IMAGE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_LOCAL_SUFFIXES = (".local", ".lan", ".home", ".internal")


class OnTheAirVideoError(Exception):
    """Generic error talking to OnTheAir Video."""


class OnTheAirVideoConnectionError(OnTheAirVideoError):
    """The application could not be reached."""


class OnTheAirVideoAuthError(OnTheAirVideoError):
    """Authentication failed or is required."""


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
        _LOGGER.debug("Could not resolve %s (%s); treating it as local", candidate, err)
        return True

    resolved = {str(info[4][0]) for info in infos}
    for item in resolved:
        try:
            if not _address_is_local(ipaddress.ip_address(item)):
                return False
        except ValueError:
            _LOGGER.debug("Ignoring unparsable resolved address %s", item)
    return True


def _address_is_local(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True for addresses that only exist inside a local network."""
    if isinstance(address, ipaddress.IPv4Address) and address in _CGNAT:
        # Shared address space, used by VPN overlays such as Tailscale.
        return True
    return bool(
        address.is_private or address.is_loopback or address.is_link_local or address.is_unspecified
    )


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
        # Built by hand: aiohttp.BasicAuth and the ``auth`` argument are
        # deprecated and disappear in aiohttp 4.
        self._headers: dict[str, str] = {}
        if username:
            token = base64.b64encode(f"{username}:{password or ''}".encode()).decode("ascii")
            self._headers["Authorization"] = f"Basic {token}"
        # Remembers which HTTP verb a command endpoint accepted.
        self._verb_cache: dict[str, str] = {}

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
    def headers(self) -> dict[str, str]:
        """Return the request headers (the Authorization header, if any)."""
        return dict(self._headers)

    def url(self, path: str) -> str:
        """Return an absolute URL for ``path``."""
        return f"{self.base_url}/{path.lstrip('/')}"

    async def _request(
        self,
        method: str,
        path: str,
        params: Mapping[str, Any] | None = None,
        raise_for_status: bool = True,
    ) -> aiohttp.ClientResponse:
        """Perform a single request and return the raw response."""
        try:
            response = await self._session.request(
                method,
                self.url(path),
                params=params,
                headers=self._headers,
                timeout=self._timeout,
                ssl=self.ssl_option,
                # Never follow a redirect: aiohttp would re-send the Basic
                # auth header to the redirect target.
                allow_redirects=False,
            )
        except TimeoutError as err:
            raise OnTheAirVideoConnectionError(f"Timeout on {path}") from err
        except aiohttp.ClientError as err:
            raise OnTheAirVideoConnectionError(
                f"Cannot reach {path}: {type(err).__name__}"
            ) from err

        if response.status in (401, 403):
            response.release()
            raise OnTheAirVideoAuthError(
                f"OnTheAir Video refused the credentials (HTTP {response.status})"
            )

        if 300 <= response.status < 400:
            response.release()
            raise OnTheAirVideoError(
                f"{path} redirected (HTTP {response.status}); "
                "redirects are not followed for security reasons"
            )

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

    async def _get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET ``path`` and decode the JSON body."""
        response = await self._request("GET", path, params)
        try:
            raw = await self._read_capped(response, MAX_JSON_BYTES, path)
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

    async def _command(self, path: str, params: Mapping[str, Any] | None = None) -> None:
        """Fire a control command, discovering the accepted HTTP verb once."""
        methods: tuple[str, ...]
        if path in self._verb_cache:
            methods = (self._verb_cache[path],)
        else:
            methods = _COMMAND_METHODS

        last_status: int | None = None
        for method in methods:
            response = await self._request(method, path, params, raise_for_status=False)
            status = response.status
            response.release()

            if status < 400:
                self._verb_cache[path] = method
                _LOGGER.debug("Command %s %s -> HTTP %s", method, path, status)
                return

            last_status = status
            if status not in _METHOD_NOT_SUPPORTED:
                # The endpoint exists but rejected the request, so do not keep
                # hammering it with other verbs.
                break

        raise OnTheAirVideoError(f"Command {path} failed (HTTP {last_status})")

    # -- reads ---------------------------------------------------------

    async def async_get_playback(self) -> dict[str, Any]:
        """Return the playback status."""
        data = await self._get_json("/playback")
        if isinstance(data, dict):
            return data
        raise OnTheAirVideoError("Playback status is not a JSON object")

    async def async_get_playing(self) -> dict[str, Any] | None:
        """Return what is on air right now.

        Softron's own sample web pages read this endpoint for the clip name
        and the remaining time, so it is the authoritative source for both.
        """
        data = await self._get_json("/playback/playing")
        return data if isinstance(data, dict) else None

    async def async_get_current_item(self) -> dict[str, Any] | None:
        """Return the full record of the currently playing item, if any."""
        data = await self._get_json("/playback/current_item/")
        return data if isinstance(data, dict) else None

    async def async_get_playlists(self) -> list[dict[str, Any]]:
        """Return the list of open playlists."""
        data = await self._get_json("/playlists")
        items: list[Any] = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for key in ("playlists", "items", "documents"):
                value = data.get(key)
                if isinstance(value, list):
                    items = value
                    break
        return [item for item in items[:MAX_PLAYLISTS] if isinstance(item, dict)]

    async def async_get_thumbnail(self) -> tuple[bytes, str] | None:
        """Return a snapshot of the video output, if the build offers one."""
        # Softron's sample pages add a timestamp so no cache in between hands
        # back a stale frame.
        response = await self._request(
            "GET",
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
        """Start playback."""
        await self._command("/playback/play")

    async def async_pause(self) -> None:
        """Pause playback."""
        await self._command("/playback/pause")

    async def async_stop(self) -> None:
        """Stop playback."""
        await self._command("/playback/stop")

    async def async_skip_next(self, live_only: bool = False) -> None:
        """Skip to the next clip, optionally only to the next live item."""
        params = {"live_only": "1"} if live_only else None
        await self._command("/playback/skip_next", params)

    async def async_skip_previous(self) -> None:
        """Skip to the previous clip."""
        await self._command("/playback/skip_previous")

    async def async_set_clocked_items(self, enabled: bool) -> None:
        """Enable or disable the time markers (clocked items) on all playlists."""
        await self._command("/playback/clocked_items", {"enabled": "1" if enabled else "0"})

    async def async_check_connection(self) -> dict[str, Any]:
        """Validate host, port and credentials."""
        return await self.async_get_playback()

    async def async_probe(self) -> bool:
        """Return True when this address really answers like OnTheAir Video.

        Used by discovery, where a false positive must never reach the user.
        """
        try:
            data = await self.async_get_playback()
        except OnTheAirVideoAuthError:
            # A password protected instance is still an instance.
            return True
        except OnTheAirVideoError:
            return False
        return isinstance(data, dict)
