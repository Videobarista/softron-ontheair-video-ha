"""WebSocket push tests against a real local server."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from custom_components.softron_ontheair_video.api import OnTheAirVideoClient
from custom_components.softron_ontheair_video.const import WS_PROTOCOL
from custom_components.softron_ontheair_video.websocket import OnTheAirVideoWebSocket
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession


@pytest.fixture(autouse=True)
def _allow_local_sockets(socket_enabled: None) -> None:
    """Allow real sockets for the local test server; connects stay limited to 127.0.0.1."""


async def _start(app: web.Application) -> TestServer:
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    return server


def _coordinator(hass: HomeAssistant, port: int) -> MagicMock:
    coordinator = MagicMock()
    coordinator.client = OnTheAirVideoClient(async_get_clientsession(hass), "127.0.0.1", port)
    return coordinator


async def test_push_messages_reach_the_coordinator(hass: HomeAssistant) -> None:
    """Messages are unwrapped and handed over; the protocol is announced."""
    protocols: list[str] = []
    sent = asyncio.Event()

    async def playback(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(protocols=(WS_PROTOCOL,))
        await ws.prepare(request)
        protocols.append(ws.ws_protocol or "")
        await ws.send_str("not json")
        await ws.send_str("[" * 200_000)  # nested beyond reason: ignored, no crash
        await ws.send_json({"data": {"item_display_name": "Live show", "item_remaining": 90}})
        sent.set()
        await asyncio.sleep(0.2)
        await ws.close()
        return ws

    app = web.Application()
    app.router.add_get("/playback", playback)
    server = await _start(app)
    coordinator = _coordinator(hass, server.port)
    listener = OnTheAirVideoWebSocket(hass, coordinator)

    task = asyncio.create_task(listener.run())
    try:
        await asyncio.wait_for(sent.wait(), 5)
        for _ in range(50):
            if coordinator.handle_push.called:
                break
            await asyncio.sleep(0.02)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await server.close()

    assert protocols == [WS_PROTOCOL]
    coordinator.handle_push.assert_called_once_with(
        {"item_display_name": "Live show", "item_remaining": 90}
    )
    coordinator.set_push_active.assert_any_call(True)
    # Cancelling (entry unload) always hands control back to polling.
    coordinator.set_push_active.assert_called_with(False)


async def test_gives_up_when_push_is_not_offered(hass: HomeAssistant) -> None:
    """A build without the WebSocket falls back to polling for good."""
    server = await _start(web.Application())  # every path is a 404
    coordinator = _coordinator(hass, server.port)
    listener = OnTheAirVideoWebSocket(hass, coordinator)

    with patch("custom_components.softron_ontheair_video.websocket._BACKOFF", (0,)):
        await asyncio.wait_for(listener.run(), 10)
    await server.close()

    coordinator.handle_push.assert_not_called()
    coordinator.set_push_active.assert_called_with(False)


async def test_stops_on_refused_credentials(hass: HomeAssistant) -> None:
    """A 401 on the WebSocket ends push without retrying."""
    attempts: list[int] = []

    async def denied(_: web.Request) -> web.Response:
        attempts.append(1)
        return web.Response(status=401)

    app = web.Application()
    app.router.add_get("/playback", denied)
    server = await _start(app)
    coordinator = _coordinator(hass, server.port)
    listener = OnTheAirVideoWebSocket(hass, coordinator)

    await asyncio.wait_for(listener.run(), 10)
    await server.close()
    assert attempts == [1]


async def test_reconnects_after_a_drop(hass: HomeAssistant) -> None:
    """A dropped connection is re-established."""
    connections: list[int] = []

    async def playback(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(protocols=(WS_PROTOCOL,))
        await ws.prepare(request)
        connections.append(1)
        await ws.send_json({"item_remaining": 10})
        await ws.close()
        return ws

    app = web.Application()
    app.router.add_get("/playback", playback)
    server = await _start(app)
    coordinator = _coordinator(hass, server.port)
    listener = OnTheAirVideoWebSocket(hass, coordinator)

    with patch("custom_components.softron_ontheair_video.websocket._BACKOFF", (0,)):
        task = asyncio.create_task(listener.run())
        try:
            for _ in range(100):
                if len(connections) >= 2:
                    break
                await asyncio.sleep(0.02)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await server.close()

    assert len(connections) >= 2


async def test_websocket_logs_in_and_sends_the_token(hass: HomeAssistant) -> None:
    """With authentication on, a refused handshake leads to a login and a retry."""
    seen: list[str | None] = []
    connected = asyncio.Event()

    async def authorize(_: web.Request) -> web.Response:
        return web.json_response({"token": "WS-T", "level": 3})

    async def playback(request: web.Request) -> web.StreamResponse:
        seen.append(request.query.get("token"))
        if request.query.get("token") != "WS-T":
            return web.Response(status=403)
        ws = web.WebSocketResponse(protocols=(WS_PROTOCOL,))
        await ws.prepare(request)
        await ws.send_json({"playback_status": "Playing"})
        connected.set()
        await asyncio.sleep(0.2)
        await ws.close()
        return ws

    app = web.Application()
    app.router.add_put("/authorize", authorize)
    app.router.add_get("/playback", playback)
    server = await _start(app)
    coordinator = MagicMock()
    coordinator.client = OnTheAirVideoClient(
        async_get_clientsession(hass), "127.0.0.1", server.port, username="op", password="pw"
    )
    listener = OnTheAirVideoWebSocket(hass, coordinator)

    with patch("custom_components.softron_ontheair_video.websocket._BACKOFF", (0,)):
        task = asyncio.create_task(listener.run())
        try:
            await asyncio.wait_for(connected.wait(), 5)
            for _ in range(50):
                if coordinator.handle_push.called:
                    break
                await asyncio.sleep(0.02)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await server.close()

    assert seen[:2] == [None, "WS-T"]
    coordinator.handle_push.assert_called_with({"playback_status": "Playing"})
