"""Edge cases of the API client, against a real local HTTP server.

Odd answers, timeouts, lost connections and refused logins: every one of
them must end in one of the client's own errors (or a clean None), never in
a crash or a hang.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from unittest.mock import patch

from aiohttp import ClientSession, web
import pytest

from custom_components.softron_ontheair_video.api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoClient,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
    OnTheAirVideoPermissionError,
    OnTheAirVideoRefusedError,
    _reason,
    async_is_local_host,
)

from .test_api import OK, _client, _json, _status


@pytest.fixture(autouse=True)
def _allow_local_sockets(socket_enabled: None) -> None:
    """Allow real sockets for the local test server; connects stay limited to 127.0.0.1."""


@pytest.fixture
async def session() -> AsyncGenerator[ClientSession]:
    """Return a plain client session."""
    async with ClientSession() as client_session:
        yield client_session


def _slow(seconds: float) -> web.RequestHandler:
    async def handler(_: web.Request) -> web.Response:
        await asyncio.sleep(seconds)
        return web.json_response(OK)

    return handler


def _raw(body: bytes, status: int = 200, content_type: str = "application/json"):
    async def handler(_: web.Request) -> web.Response:
        return web.Response(body=body, status=status, content_type=content_type)

    return handler


async def test_client_properties(session: ClientSession) -> None:
    """Host, port, URLs and the TLS option follow the configuration."""
    client = OnTheAirVideoClient(session, "fd00::5", 8082, use_https=True, verify_ssl=False)
    assert client.host == "fd00::5"
    assert client.port == 8082
    assert client.base_url == "https://[fd00::5]:8082"
    assert client.websocket_url == "wss://[fd00::5]:8082"
    assert client.ssl_option is False
    assert OnTheAirVideoClient(session, "10.0.0.2", 8081).ssl_option is True


async def test_every_control_reaches_its_path(session: ClientSession) -> None:
    """Pause, previous and time markers each send their own documented request."""
    client, server, hits = await _client(
        session,
        {
            ("GET", "/playback/pause"): _json(OK),
            ("GET", "/playback/skip_previous"): _json(OK),
            ("GET", "/playback/clocked_items"): _json(OK),
            ("GET", "/playback/playing"): _json({"playback_status": "Stopped"}),
        },
    )
    try:
        await client.async_pause()
        await client.async_skip_previous()
        await client.async_set_clocked_items(True)
        await client.async_set_clocked_items(False)
        assert (await client.async_check_connection())["playback_status"] == "Stopped"
    finally:
        await server.close()
    assert hits == [
        "GET /playback/pause",
        "GET /playback/skip_previous",
        "GET /playback/clocked_items?enabled=1",
        "GET /playback/clocked_items?enabled=0",
        "GET /playback/playing",
    ]


async def test_timeouts_are_connection_errors(session: ClientSession) -> None:
    """A Mac that stops answering mid-request is unreachable, not a fault."""
    client, server, _ = await _client(
        session,
        {("GET", "/playback/playing"): _slow(2), ("GET", "/playback/stop"): _slow(2)},
        timeout=0.2,
    )
    try:
        with pytest.raises(OnTheAirVideoConnectionError):
            await client.async_get_playing()
        with pytest.raises(OnTheAirVideoConnectionError):
            await client.async_stop()
    finally:
        await server.close()


async def test_unexpected_shapes(session: ClientSession) -> None:
    """Answers of the wrong kind are refused or treated as empty, never trusted."""
    client, server, _ = await _client(
        session,
        {
            ("GET", "/info"): _json(["not", "an", "object"]),
            ("GET", "/playback/playing"): _json("text"),
            ("GET", "/playlists"): _json({"not": "a list"}),
            ("GET", "/playlists/0/items"): _json({"not": "a list"}),
            ("GET", "/playlists/1"): _raw(b""),
        },
    )
    try:
        with pytest.raises(OnTheAirVideoError):
            await client.async_get_info()
        with pytest.raises(OnTheAirVideoError):
            await client.async_get_playing()
        assert await client.async_get_playlists() is None
        assert await client.async_get_playlist_items(0) == []
        with pytest.raises(OnTheAirVideoError, match="Empty response"):
            await client.async_get_playlist(1)
    finally:
        await server.close()


async def test_listed_playlists_are_cleaned(session: ClientSession) -> None:
    """Only playlist objects are taken from the list of open playlists."""
    client, server, _ = await _client(
        session, {("GET", "/playlists"): _json([{"unique_id": "PL-1"}, "junk", 3])}
    )
    try:
        assert await client.async_get_playlists() == [{"unique_id": "PL-1"}]
    finally:
        await server.close()


async def test_login_edge_cases(session: ClientSession) -> None:
    """Refused, broken or timed-out logins end in the right error."""
    no_user = OnTheAirVideoClient(session, "127.0.0.1", 9)
    with pytest.raises(OnTheAirVideoAuthError):
        await no_user.async_login()

    for handler, error in (
        (_status(401), OnTheAirVideoAuthError),
        (_raw(b"{not json"), OnTheAirVideoError),
        (_slow(2), OnTheAirVideoConnectionError),
    ):
        client, server, _ = await _client(
            session,
            {("PUT", "/authorize"): handler},
            username="user1",
            password="pw",
            timeout=0.2,
        )
        try:
            with pytest.raises(error):
                await client.async_login()
        finally:
            await server.close()


async def test_login_once_for_parallel_requests(session: ClientSession) -> None:
    """Two requests that both need a login share one /authorize."""
    logins: list[str] = []

    async def authorize(_: web.Request) -> web.Response:
        logins.append("login")
        await asyncio.sleep(0.05)
        return web.json_response({"token": "T", "level": 4})

    async def playing(request: web.Request) -> web.Response:
        if request.query.get("token") != "T":
            return web.Response(status=403)
        return web.json_response({"playback_status": "Stopped"})

    client, server, _ = await _client(
        session,
        {("PUT", "/authorize"): authorize, ("GET", "/playback/playing"): playing},
        username="user1",
        password="pw",
    )
    try:
        await asyncio.gather(client.async_get_playing(), client.async_get_playing())
    finally:
        await server.close()
    assert logins == ["login"]


async def test_refusal_with_unreadable_body(session: ClientSession) -> None:
    """A 422 whose body cannot be read is still a refusal, without a reason."""

    async def broken(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(status=422)
        response.content_length = 10_000
        await response.prepare(request)
        await response.write(b'{"error": ')
        request.transport.close()
        return response

    client, server, _ = await _client(session, {("GET", "/playback/stop"): broken})
    try:
        with pytest.raises(OnTheAirVideoRefusedError) as err:
            await client.async_stop()
        assert err.value.status == 422
        assert not isinstance(err.value, OnTheAirVideoPermissionError)
    finally:
        await server.close()


def _image_then(action: str) -> web.RequestHandler:
    """Send image headers, then stall or drop the connection."""

    async def handler(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "image/jpeg"})
        response.content_length = 10_000
        await response.prepare(request)
        await response.write(b"\xff\xd8")
        if action == "stall":
            await asyncio.sleep(2)
        else:
            request.transport.close()
        return response

    return handler


async def test_thumbnail_edges(session: ClientSession) -> None:
    """No preview for an error, an empty image or a transfer that breaks off."""
    for handler in (
        _status(404),
        _raw(b"", content_type="image/jpeg"),
        _image_then("stall"),
        _image_then("drop"),
    ):
        client, server, _ = await _client(
            session, {("GET", "/playback/thumbnail"): handler}, timeout=0.2
        )
        try:
            assert await client.async_get_thumbnail() is None
        finally:
            await server.close()


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b'{"error": "No playlist opened"}', "No playlist opened"),
        (b"Nothing is playing", "Nothing is playing"),
        (b"<html>error</html>", None),
        (b"[1, 2]", None),
        (b'{"error": 42}', None),
        (b"", None),
        ({"error": "Bad\x00 value\n"}, "Bad value"),
        ({"error": "x" * 500}, "x" * 200),
    ],
)
def test_reason_is_cleaned(body: bytes | dict, reason: str | None) -> None:
    """OnTheAir Video's reason is shown as plain, short text, or not at all."""
    assert _reason(body) == reason


async def test_local_host_by_name() -> None:
    """Names are resolved; a public answer is refused, a failed lookup is not."""
    loop = asyncio.get_running_loop()

    def resolves_to(address: str) -> list[tuple]:
        return [(2, 1, 6, "", (address, 0))]

    with patch.object(loop, "getaddrinfo", return_value=resolves_to("8.8.8.8")):
        assert await async_is_local_host("playout.example.com") is False
    with patch.object(loop, "getaddrinfo", return_value=resolves_to("192.168.1.5")):
        assert await async_is_local_host("playout.example.com") is True
    with patch.object(loop, "getaddrinfo", return_value=resolves_to("not-an-ip")):
        assert await async_is_local_host("playout.example.com") is True
    with patch.object(loop, "getaddrinfo", side_effect=OSError("no such host")):
        assert await async_is_local_host("playout.example.com") is True
    assert await async_is_local_host("localhost") is True
    assert await async_is_local_host("playout-mac.local") is True
    assert await async_is_local_host("100.64.1.2") is True  # VPN overlay (CGNAT)
