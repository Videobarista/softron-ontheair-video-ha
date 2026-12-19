"""API client tests against a real local HTTP server.

These run the real aiohttp stack, so redirect handling, size limits and the
token login behave exactly as they would against OnTheAir Video.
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
    OnTheAirVideoPermissionError,
    OnTheAirVideoRefusedError,
    async_is_local_host,
)
from custom_components.softron_ontheair_video.const import (
    MAX_IMAGE_BYTES,
    MAX_JSON_BYTES,
    MAX_PLAYLIST_ITEMS,
)

Handler = Callable[[web.Request], web.StreamResponse]
OK = {"success": True}


@pytest.fixture(autouse=True)
def _allow_local_sockets(socket_enabled: None) -> None:
    """Allow real sockets for the local test server; connects stay limited to 127.0.0.1."""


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
            hits.append(f"{request.method} {request.path_qs}")
            return await handler(request)

        return wrapped

    for (method, path), handler in routes.items():
        app.router.add_route(method, path, track(handler))
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    client = OnTheAirVideoClient(session, "127.0.0.1", server.port, **kwargs)
    return client, server, hits


def _status(code: int) -> Handler:
    async def handler(_: web.Request) -> web.Response:
        return web.Response(status=code)

    return handler


async def _html(_: web.Request) -> web.Response:
    return web.Response(text="x", content_type="text/html")


def _json(body: object) -> Handler:
    async def handler(_: web.Request) -> web.Response:
        return web.json_response(body)

    return handler


async def test_playing_status(session: ClientSession) -> None:
    """GET /playback/playing is the playback status."""
    client, server, _ = await _client(
        session, {("GET", "/playback/playing"): _json({"playback_status": "Playing"})}
    )
    try:
        assert (await client.async_get_playing())["playback_status"] == "Playing"
    finally:
        await server.close()


async def test_commands_are_get_and_check_success(session: ClientSession) -> None:
    """Controls are GET requests; success false is a refusal with its reason."""
    client, server, hits = await _client(
        session,
        {
            ("GET", "/playback/resume"): _json(OK),
            ("GET", "/playback/cue_trigger"): _json(OK),
            ("GET", "/playback/stop"): _json({"success": False, "error": "Nothing is playing"}),
        },
    )
    try:
        await client.async_resume()
        await client.async_space_bar()
        with pytest.raises(OnTheAirVideoError, match="Nothing is playing"):
            await client.async_stop()
        assert hits == [
            "GET /playback/resume",
            "GET /playback/cue_trigger",
            "GET /playback/stop",
        ]
    finally:
        await server.close()


async def test_422_carries_the_reason(session: ClientSession) -> None:
    """A 422 is a refusal with OnTheAir Video's own reason, not a fault."""

    async def refused(_: web.Request) -> web.Response:
        return web.json_response({"success": False, "error": "No playlist is open"}, status=422)

    client, server, _ = await _client(session, {("GET", "/playback/play"): refused})
    try:
        with pytest.raises(OnTheAirVideoRefusedError) as err:
            await client.async_play()
        assert err.value.reason == "No playlist is open"
        assert err.value.status == 422
    finally:
        await server.close()


async def test_422_without_a_reason(session: ClientSession) -> None:
    """A bare 422 is still a refusal."""
    client, server, _ = await _client(session, {("GET", "/playback/play"): _status(422)})
    try:
        with pytest.raises(OnTheAirVideoRefusedError):
            await client.async_play()
    finally:
        await server.close()


async def test_server_error_is_a_fault(session: ClientSession) -> None:
    """A 500 is not operating feedback."""
    client, server, _ = await _client(session, {("GET", "/playback/play"): _status(500)})
    try:
        with pytest.raises(OnTheAirVideoError) as err:
            await client.async_play()
        assert not isinstance(err.value, OnTheAirVideoRefusedError)
    finally:
        await server.close()


async def test_cue_and_recue(session: ClientSession) -> None:
    """Cue is a pause while stopped; re-cue pauses a clip at its first frame."""
    client, server, hits = await _client(
        session,
        {
            ("GET", "/playback/pause"): _json(OK),
            ("GET", "/playlists/{n}/items/{m}/pause"): _json(OK),
        },
    )
    try:
        await client.async_cue()
        await client.async_recue("PL 1", "ITEM-1")
        assert hits == [
            "GET /playback/pause",
            "GET /playlists/PL%201/items/ITEM-1/pause?position_relative_seconds=0",
        ]
    finally:
        await server.close()


async def test_skip_next_live_only(session: ClientSession) -> None:
    """Skip to next live uses the documented live_only parameter."""
    client, server, hits = await _client(session, {("GET", "/playback/skip_next"): _json(OK)})
    try:
        await client.async_skip_next(live_only=True)
        assert hits == ["GET /playback/skip_next?live_only=1"]
    finally:
        await server.close()


async def test_playlist_and_items(session: ClientSession) -> None:
    """Playlists are addressed by unique id, safely encoded."""
    client, server, hits = await _client(
        session,
        {
            ("GET", "/playlists/{n}"): _json({"unique_id": "A B", "loop": True}),
            ("GET", "/playlists/{n}/items"): _json([{"unique_id": "1"}, "junk"]),
        },
    )
    try:
        assert (await client.async_get_playlist("A B"))["loop"] is True
        assert await client.async_get_playlist_items("A B") == [{"unique_id": "1"}]
        assert hits == ["GET /playlists/A%20B", "GET /playlists/A%20B/items"]
    finally:
        await server.close()


async def test_playlist_items_are_capped(session: ClientSession) -> None:
    """An absurd number of items is cut down."""
    body = json.dumps([{"unique_id": str(i)} for i in range(MAX_PLAYLIST_ITEMS + 500)])

    async def many(_: web.Request) -> web.Response:
        return web.Response(text=body, content_type="application/json")

    client, server, _ = await _client(session, {("GET", "/playlists/{n}/items"): many})
    try:
        assert len(await client.async_get_playlist_items("PL")) == MAX_PLAYLIST_ITEMS
    finally:
        await server.close()


async def test_no_login_when_not_required(session: ClientSession) -> None:
    """An instance without authentication never sees the password."""
    client, server, hits = await _client(
        session,
        {("GET", "/playback/playing"): _json({"is_playing": False})},
        username="operator",
        password="secret",
    )
    try:
        await client.async_get_playing()
        assert hits == ["GET /playback/playing"]
    finally:
        await server.close()


async def test_token_login(session: ClientSession) -> None:
    """A 403 leads to PUT /authorize; the token then rides along in the query."""
    logins: list[dict] = []

    async def authorize(request: web.Request) -> web.Response:
        logins.append(await request.json())
        return web.json_response({"token": "T0K3N", "level": 3})

    async def playing(request: web.Request) -> web.Response:
        if request.query.get("token") != "T0K3N":
            return web.Response(status=403)
        return web.json_response({"is_playing": True})

    client, server, hits = await _client(
        session,
        {("PUT", "/authorize"): authorize, ("GET", "/playback/playing"): playing},
        username="operator",
        password="secret",
    )
    try:
        assert (await client.async_get_playing())["is_playing"] is True
        assert logins == [{"username": "operator", "password": "secret"}]
        assert client.access_level == 3
        # The second request reuses the token without a new login.
        await client.async_get_playing()
        assert hits == [
            "GET /playback/playing",
            "PUT /authorize",
            "GET /playback/playing?token=T0K3N",
            "GET /playback/playing?token=T0K3N",
        ]
    finally:
        await server.close()


async def test_token_renewed_after_restart(session: ClientSession) -> None:
    """After OnTheAir Video restarts, its old token gets a 401 and is renewed once."""
    issued = iter(["FIRST", "SECOND"])
    valid: set[str] = set()

    async def authorize(_: web.Request) -> web.Response:
        token = next(issued)
        valid.add(token)
        return web.json_response({"token": token, "level": 4})

    async def playing(request: web.Request) -> web.Response:
        token = request.query.get("token")
        if token is None:
            return web.Response(status=403)
        if token not in valid:
            return web.Response(status=401)
        return web.json_response({"is_playing": False})

    client, server, hits = await _client(
        session,
        {("PUT", "/authorize"): authorize, ("GET", "/playback/playing"): playing},
        username="operator",
        password="secret",
    )
    try:
        await client.async_get_playing()
        valid.clear()  # OnTheAir Video was restarted: every token is gone.
        await client.async_get_playing()
        assert hits[-3:] == [
            "GET /playback/playing?token=FIRST",
            "PUT /authorize",
            "GET /playback/playing?token=SECOND",
        ]
    finally:
        await server.close()


async def test_wrong_password(session: ClientSession) -> None:
    """A login without token is an auth error (re-authentication prompt)."""
    client, server, _ = await _client(
        session,
        {
            ("PUT", "/authorize"): _json({"error": "Wrong password", "level": 0}),
            ("GET", "/playback/playing"): _status(403),
        },
        username="operator",
        password="wrong",
    )
    try:
        with pytest.raises(OnTheAirVideoAuthError):
            await client.async_get_playing()
    finally:
        await server.close()


async def test_login_required_without_credentials(session: ClientSession) -> None:
    """An instance that requires a login, without credentials configured."""

    async def forbidden(_: web.Request) -> web.Response:
        return web.Response(status=403)

    client, server, hits = await _client(session, {("GET", "/playback/playing"): forbidden})
    try:
        with pytest.raises(OnTheAirVideoAuthError):
            await client.async_get_playing()
        assert "PUT /authorize" not in hits
    finally:
        await server.close()


async def test_insufficient_access_level(session: ClientSession) -> None:
    """Logged in as a read-only user, a command is a permission error."""

    async def authorize(_: web.Request) -> web.Response:
        return web.json_response({"token": "RO", "level": 1})

    async def play(_: web.Request) -> web.Response:
        return web.Response(status=403)

    client, server, _ = await _client(
        session,
        {("PUT", "/authorize"): authorize, ("GET", "/playback/play"): play},
        username="viewer",
        password="x",
    )
    try:
        with pytest.raises(OnTheAirVideoPermissionError):
            await client.async_play()
    finally:
        await server.close()


async def test_redirect_is_never_followed(session: ClientSession) -> None:
    """A redirect would carry the token to another place, so it is refused."""

    async def redirect(_: web.Request) -> web.Response:
        raise web.HTTPFound("/elsewhere")

    client, server, hits = await _client(
        session,
        {("GET", "/playback/playing"): redirect, ("GET", "/elsewhere"): _json({"leak": 1})},
    )
    try:
        with pytest.raises(OnTheAirVideoError, match="redirect"):
            await client.async_get_playing()
        assert not any("elsewhere" in hit for hit in hits)
    finally:
        await server.close()


async def test_oversized_json_is_refused(session: ClientSession) -> None:
    """A response larger than the limit is never loaded into memory."""

    async def huge(request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse()
        response.content_type = "application/json"
        await response.prepare(request)
        chunk = b" " * 65536
        sent = 0
        while sent <= MAX_JSON_BYTES:
            await response.write(chunk)
            sent += len(chunk)
        return response

    client, server, _ = await _client(session, {("GET", "/playback/playing"): huge})
    try:
        with pytest.raises(OnTheAirVideoError, match="limit"):
            await client.async_get_playing()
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

    client, server, _ = await _client(session, {("GET", "/playback/playing"): html})
    try:
        with pytest.raises(OnTheAirVideoError, match="Invalid JSON"):
            await client.async_get_playing()
    finally:
        await server.close()


async def test_deeply_nested_json(session: ClientSession) -> None:
    """JSON nested beyond reason is a clean error, not a crash."""

    async def nested(_: web.Request) -> web.Response:
        return web.Response(text="[" * 200_000, content_type="application/json")

    client, server, _ = await _client(session, {("GET", "/playback/playing"): nested})
    try:
        with pytest.raises(OnTheAirVideoError, match="nested too deeply"):
            await client.async_get_playing()
    finally:
        await server.close()


async def test_thumbnail(session: ClientSession) -> None:
    """A JPEG is returned with a cache-busting timestamp; other content is ignored."""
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

    client, server, hits = await _client(session, {("GET", "/playback/thumbnail"): _html})
    try:
        # Answered with 200, but HTML instead of an image: not used as artwork.
        assert await client.async_get_thumbnail() is None
        assert len(hits) == 1
    finally:
        await server.close()


async def test_probe(session: ClientSession) -> None:
    """Discovery only accepts an address that answers /info as OnTheAir Video."""
    client, server, _ = await _client(
        session, {("GET", "/info"): _json({"application_name": "OnTheAir Video"})}
    )
    try:
        assert await client.async_probe() is True
    finally:
        await server.close()

    client, server, _ = await _client(
        session, {("GET", "/info"): _json({"application_name": "Something else"})}
    )
    try:
        assert await client.async_probe() is False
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
        await client.async_get_playing()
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
