"""API client tests against a real local HTTP server.

These run the real aiohttp stack, so redirect handling, size limits and verb
fallback behave exactly as they would against OnTheAir Video.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
import json

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
import pytest

from custom_components.softron_ontheair_video.api import (
    OnTheAirVideoAuthError,
    OnTheAirVideoClient,
    OnTheAirVideoConnectionError,
    OnTheAirVideoError,
    async_is_local_host,
)
from custom_components.softron_ontheair_video.const import MAX_IMAGE_BYTES, MAX_JSON_BYTES


@pytest.fixture(autouse=True)
def _allow_local_sockets(socket_enabled: None) -> None:
    """Allow real sockets for the local test server; connects stay limited to 127.0.0.1."""


Handler = Callable[[web.Request], web.StreamResponse]


@pytest.fixture
async def session() -> AsyncGenerator[ClientSession]:
    """Return a plain client session."""
    async with ClientSession() as client_session:
        yield client_session


async def _client(
    session: ClientSession, routes: dict[tuple[str, str], Handler], **kwargs: object
) -> tuple[OnTheAirVideoClient, TestServer, list[str]]:
    """Start a server with ``routes`` and return a client pointed at it."""
    hits: list[str] = []
    app = web.Application()

    def track(handler: Handler) -> Handler:
        async def wrapped(request: web.Request) -> web.StreamResponse:
            hits.append(f"{request.method} {request.path}")
            return await handler(request)

        return wrapped

    for (method, path), handler in routes.items():
        app.router.add_route(method, path, track(handler))
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    client = OnTheAirVideoClient(session, "127.0.0.1", server.port, **kwargs)
    return client, server, hits


async def test_playback_json(session: ClientSession) -> None:
    """A normal status call returns the decoded object."""

    async def playback(_: web.Request) -> web.Response:
        return web.json_response({"status": "playing"})

    client, server, _ = await _client(session, {("GET", "/playback"): playback})
    try:
        assert await client.async_get_playback() == {"status": "playing"}
    finally:
        await server.close()


async def test_playing_endpoint(session: ClientSession) -> None:
    """The /playback/playing endpoint from Softron's sample page is used."""

    async def playing(_: web.Request) -> web.Response:
        return web.json_response({"item_display_name": "Promo", "item_remaining": 12.5})

    client, server, _ = await _client(session, {("GET", "/playback/playing"): playing})
    try:
        assert (await client.async_get_playing())["item_remaining"] == 12.5
    finally:
        await server.close()


async def test_redirect_is_never_followed(session: ClientSession) -> None:
    """A redirect would leak Basic auth to another host, so it is refused."""

    async def redirect(_: web.Request) -> web.Response:
        raise web.HTTPFound("/elsewhere")

    async def elsewhere(_: web.Request) -> web.Response:
        return web.json_response({"leaked": True})

    client, server, hits = await _client(
        session,
        {("GET", "/playback"): redirect, ("GET", "/elsewhere"): elsewhere},
        username="operator",
        password="secret",
    )
    try:
        with pytest.raises(OnTheAirVideoError, match="redirect"):
            await client.async_get_playback()
        assert "GET /elsewhere" not in hits
    finally:
        await server.close()


async def test_credentials_sent_as_basic_auth(session: ClientSession) -> None:
    """Credentials go out as a standard Basic Authorization header."""
    seen: list[str] = []

    async def playback(request: web.Request) -> web.Response:
        seen.append(request.headers.get("Authorization", ""))
        return web.json_response({"status": "stopped"})

    client, server, _ = await _client(
        session, {("GET", "/playback"): playback}, username="operator", password="sécret"
    )
    try:
        await client.async_get_playback()
        assert seen == ["Basic b3BlcmF0b3I6c8OpY3JldA=="]
    finally:
        await server.close()


async def test_no_credentials_no_header(session: ClientSession) -> None:
    """Without a username nothing is sent."""
    seen: list[str | None] = []

    async def playback(request: web.Request) -> web.Response:
        seen.append(request.headers.get("Authorization"))
        return web.json_response({})

    client, server, _ = await _client(session, {("GET", "/playback"): playback})
    try:
        await client.async_get_playback()
        assert seen == [None]
    finally:
        await server.close()


async def test_refused_credentials(session: ClientSession) -> None:
    """HTTP 401 becomes an auth error (and so a re-authentication prompt)."""

    async def denied(_: web.Request) -> web.Response:
        return web.Response(status=401)

    client, server, _ = await _client(session, {("GET", "/playback"): denied})
    try:
        with pytest.raises(OnTheAirVideoAuthError):
            await client.async_get_playback()
    finally:
        await server.close()


async def test_oversized_json_is_refused(session: ClientSession) -> None:
    """A response larger than the limit is never loaded into memory."""

    async def huge(_: web.Request) -> web.StreamResponse:
        response = web.StreamResponse()
        response.content_type = "application/json"
        await response.prepare(_)
        chunk = b" " * 65536
        sent = 0
        while sent <= MAX_JSON_BYTES:
            await response.write(chunk)
            sent += len(chunk)
        return response

    client, server, _ = await _client(session, {("GET", "/playback"): huge})
    try:
        with pytest.raises(OnTheAirVideoError, match="limit"):
            await client.async_get_playback()
    finally:
        await server.close()


async def test_declared_oversize_is_refused_up_front(session: ClientSession) -> None:
    """A Content-Length over the limit is refused before reading."""

    async def big(_: web.Request) -> web.Response:
        return web.Response(body=b"x" * (MAX_IMAGE_BYTES + 1), content_type="image/jpeg")

    client, server, _ = await _client(session, {("GET", "/playback/thumbnail"): big})
    try:
        with pytest.raises(OnTheAirVideoError, match="limit"):
            await client.async_get_thumbnail()
    finally:
        await server.close()


async def test_invalid_json(session: ClientSession) -> None:
    """Non-JSON content is a clean error."""

    async def html(_: web.Request) -> web.Response:
        return web.Response(text="<html>", content_type="text/html")

    client, server, _ = await _client(session, {("GET", "/playback"): html})
    try:
        with pytest.raises(OnTheAirVideoError, match="Invalid JSON"):
            await client.async_get_playback()
    finally:
        await server.close()


async def test_playback_must_be_an_object(session: ClientSession) -> None:
    """A JSON array where an object belongs is refused."""

    async def array(_: web.Request) -> web.Response:
        return web.json_response([1, 2, 3])

    client, server, _ = await _client(session, {("GET", "/playback"): array})
    try:
        with pytest.raises(OnTheAirVideoError):
            await client.async_get_playback()
    finally:
        await server.close()


async def test_thumbnail_requires_an_image(session: ClientSession) -> None:
    """Only real image content is used as artwork."""

    async def page(_: web.Request) -> web.Response:
        return web.Response(text="<html>", content_type="text/html")

    client, server, _ = await _client(session, {("GET", "/playback/thumbnail"): page})
    try:
        assert await client.async_get_thumbnail() is None
    finally:
        await server.close()


async def test_thumbnail_ok_and_cache_busted(session: ClientSession) -> None:
    """A JPEG is returned, requested with a timestamp like Softron's page."""
    seen: list[str] = []

    async def jpeg(request: web.Request) -> web.Response:
        seen.append(request.query.get("timestamp", ""))
        return web.Response(body=b"\xff\xd8\xff\xe0", content_type="image/jpeg")

    client, server, _ = await _client(session, {("GET", "/playback/thumbnail"): jpeg})
    try:
        assert await client.async_get_thumbnail() == (b"\xff\xd8\xff\xe0", "image/jpeg")
        assert seen[0].isdigit()
    finally:
        await server.close()


async def test_command_verb_fallback_is_cached(session: ClientSession) -> None:
    """When GET is not allowed, PUT is tried, and remembered."""

    async def not_allowed(_: web.Request) -> web.Response:
        return web.Response(status=405)

    async def accepted(_: web.Request) -> web.Response:
        return web.Response(status=200)

    client, server, hits = await _client(
        session,
        {("GET", "/playback/play"): not_allowed, ("PUT", "/playback/play"): accepted},
    )
    try:
        await client.async_play()
        await client.async_play()
        assert hits == ["GET /playback/play", "PUT /playback/play", "PUT /playback/play"]
    finally:
        await server.close()


async def test_command_rejection_does_not_try_other_verbs(session: ClientSession) -> None:
    """A real refusal (not a missing verb) stops immediately."""

    async def conflict(_: web.Request) -> web.Response:
        return web.Response(status=409)

    client, server, hits = await _client(session, {("GET", "/playback/stop"): conflict})
    try:
        with pytest.raises(OnTheAirVideoError, match="409"):
            await client.async_stop()
        assert hits == ["GET /playback/stop"]
    finally:
        await server.close()


async def test_skip_next_live_only(session: ClientSession) -> None:
    """Skip to next live uses Softron's documented live_only parameter."""
    queries: list[str] = []

    async def skip(request: web.Request) -> web.Response:
        queries.append(request.query.get("live_only", ""))
        return web.Response(status=200)

    client, server, _ = await _client(session, {("GET", "/playback/skip_next"): skip})
    try:
        await client.async_skip_next(live_only=True)
        assert queries == ["1"]
    finally:
        await server.close()


async def test_playlists_are_capped(session: ClientSession) -> None:
    """An absurd number of playlists is cut down."""

    async def many(_: web.Request) -> web.Response:
        return web.Response(
            text=json.dumps([{"unique_id": str(i), "name": f"P{i}"} for i in range(5000)]),
            content_type="application/json",
        )

    client, server, _ = await _client(session, {("GET", "/playlists"): many})
    try:
        assert len(await client.async_get_playlists()) == 200
    finally:
        await server.close()


async def test_unreachable(session: ClientSession) -> None:
    """A closed port is a connection error, not a crash."""
    server = TestServer(web.Application(), host="127.0.0.1")
    await server.start_server()
    port = server.port
    await server.close()

    client = OnTheAirVideoClient(session, "127.0.0.1", port, timeout=2)
    with pytest.raises(OnTheAirVideoConnectionError):
        await client.async_get_playback()
    assert await client.async_probe() is False


@pytest.mark.parametrize(
    ("host", "local"),
    [
        ("192.168.1.50", True),
        ("10.0.0.5", True),
        ("172.16.0.5", True),
        ("127.0.0.1", True),
        ("100.101.102.103", True),  # Tailscale / CGNAT
        ("fe80::1", True),
        ("[fd00::5]", True),
        ("playout-mac.local", True),
        ("8.8.8.8", False),
        ("1.1.1.1", False),
        ("2001:4860:4860::8888", False),
        ("", False),
    ],
)
async def test_is_local_host(host: str, local: bool) -> None:
    """Only local network addresses are accepted."""
    assert await async_is_local_host(host) is local
