"""WebSocket push updates for Softron OnTheAir Video.

Softron documents a WebSocket on the ``/playback`` path of the REST API port,
with the subprotocol ``playback_update_v1``. The application only sends
messages to clients that announce a protocol it knows. With authentication
enabled, the login token goes into the query string, as for every request.

Push is an accelerator, never a dependency: polling keeps running as a slow
heartbeat while push works, and returns to full speed the moment push stops.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import OnTheAirVideoAuthError, OnTheAirVideoError
from .const import MAX_WS_MESSAGE_BYTES, WS_FAILURE_LIMIT, WS_PATH, WS_PROTOCOL

if TYPE_CHECKING:
    from .coordinator import OnTheAirVideoCoordinator

_LOGGER = logging.getLogger(__name__)

# OnTheAir Video sends timing messages many times a second while it plays and
# goes quiet when it stops. After this much silence polling takes over again
# (and shows the stop) until the next message.
_SILENCE_TIMEOUT = 5
_BACKOFF = (5, 10, 20, 40, 60)
_WRAPPER_KEYS = ("data", "info", "payload", "params", "message")


class OnTheAirVideoWebSocket:
    """Keeps one WebSocket connection alive and feeds the coordinator."""

    def __init__(self, hass: HomeAssistant, coordinator: OnTheAirVideoCoordinator) -> None:
        """Initialise the listener."""
        self._hass = hass
        self._coordinator = coordinator
        self._client = coordinator.client
        self._failures = 0
        self._ever_received = False
        self._login_first = False

    @property
    def url(self) -> str:
        """Return the WebSocket URL (without the token)."""
        return f"{self._client.websocket_url}{WS_PATH}"

    async def run(self) -> None:
        """Connect, listen and reconnect until cancelled."""
        session = async_get_clientsession(self._hass)
        attempt = 0
        auth_retried = False
        try:
            while True:
                if not self._ever_received and self._failures >= WS_FAILURE_LIMIT:
                    _LOGGER.info(
                        "%s does not offer push updates; continuing with polling only",
                        self._coordinator.config_entry.title,
                    )
                    return

                try:
                    await self._listen(session)
                    attempt = 0
                    auth_retried = False
                except aiohttp.WSServerHandshakeError as err:
                    self._failures += 1
                    if err.status in (401, 403):
                        if self._client.has_credentials and not auth_retried:
                            # No token yet, or it expired (OnTheAir Video was
                            # restarted): log in and connect again.
                            auth_retried = True
                            self._login_first = True
                            continue
                        _LOGGER.debug("WebSocket refused the login; polling only")
                        return
                    _LOGGER.debug("WebSocket handshake failed: HTTP %s", err.status)
                except OnTheAirVideoAuthError:
                    # Polling raises the re-authentication prompt; push just stops.
                    _LOGGER.debug("Login for push updates refused; polling only")
                    return
                except (aiohttp.ClientError, TimeoutError, OnTheAirVideoError) as err:
                    self._failures += 1
                    _LOGGER.debug("WebSocket connection lost: %s", type(err).__name__)

                # The line dropped (often: OnTheAir Video was quit). Poll at
                # once so Home Assistant shows it, then retry push later.
                self._coordinator.set_push_active(False, refresh=True)
                delay = _BACKOFF[min(attempt, len(_BACKOFF) - 1)]
                attempt += 1
                await asyncio.sleep(delay)
        finally:
            self._coordinator.set_push_active(False)

    async def _listen(self, session: aiohttp.ClientSession) -> None:
        """Hold one connection until it closes."""
        if self._login_first:
            self._login_first = False
            await self._client.async_login()
        params = self._client.token_params()
        async with session.ws_connect(
            self.url,
            params=params or None,
            protocols=(WS_PROTOCOL,),
            ssl=self._client.ssl_option,
            heartbeat=30,
            max_msg_size=MAX_WS_MESSAGE_BYTES,
            timeout=aiohttp.ClientWSTimeout(ws_close=10),
        ) as ws:
            _LOGGER.debug("WebSocket connected to %s", self._coordinator.config_entry.title)
            while True:
                try:
                    message = await ws.receive(timeout=_SILENCE_TIMEOUT)
                except TimeoutError:
                    # Quiet line (e.g. nothing is playing): let polling cover it.
                    self._coordinator.set_push_active(False, refresh=True)
                    continue

                if message.type == aiohttp.WSMsgType.TEXT:
                    self._handle_text(message.data)
                elif message.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.CLOSING,
                ):
                    return
                elif message.type == aiohttp.WSMsgType.ERROR:
                    raise aiohttp.ClientError("WebSocket error frame")

    def _handle_text(self, text: str) -> None:
        """Decode a message and hand it to the coordinator."""
        try:
            payload: Any = json.loads(text)
        except (ValueError, RecursionError):
            _LOGGER.debug("Ignoring a WebSocket message that is not JSON")
            return
        if not isinstance(payload, dict):
            return

        # Some messages wrap the actual values in an envelope.
        for key in _WRAPPER_KEYS:
            inner = payload.get(key)
            if isinstance(inner, dict):
                payload = inner
                break

        self._ever_received = True
        self._failures = 0
        self._coordinator.set_push_active(True)
        self._coordinator.handle_push(payload)
