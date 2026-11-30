import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from conftest import INFO, MEDIA, SCHEMA

from pygopro import (
    GoProAuthError,
    GoProCommandError,
    GoProConnectionError,
    GoProControllerUnavailableError,
    GoProHttp,
)


@pytest.fixture
async def camera():
    calls: list[str] = []
    state = {"broken": False}

    async def handler(request: web.Request) -> web.StreamResponse:
        calls.append(request.path_qs)
        if request.headers.get("Authorization") is None and request.path.startswith("/gopro/secure"):
            return web.Response(status=401)
        if state["broken"] and request.path.startswith("/gopro/"):
            return web.Response(
                status=503, text='{\n\t"err_msg" : "Unable to establish comminucation with settings controller"\n}\n'
            )
        p = request.path
        if p == "/gopro/camera/info":
            return web.json_response(INFO)
        if p == "/gopro/camera/state":
            return web.json_response({"status": {"70": 45, "29": ""}, "settings": {"2": 39, "3": 8}})
        if p == "/gp/gpControl":
            return web.json_response(SCHEMA)
        if p == "/gp/gpMediaList":
            return web.json_response(MEDIA)
        if p == "/gopro/media/last_captured":
            return web.json_response({"folder": "100GOPRO", "file": "GS010010.360"})
        if p in (
            "/gopro/camera/setting",
            "/gopro/camera/shutter/start",
            "/gp/gpControl/command/system/locate",
            "/gopro/media/hilight/moment",
        ):
            return web.json_response({})
        if p == "/videos/DCIM/100GOPRO/GS010010.360":
            return web.Response(body=b"x" * 100_000)
        return web.Response(status=404)

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handler)
    server = TestServer(app)
    await server.start_server()
    cam = GoProHttp("127.0.0.1", port=server.port, ssl=False)
    yield cam, calls, state
    await cam.close()
    await server.close()


async def test_reads(camera):
    cam, _calls, _ = camera
    info = await cam.get_info()
    assert info.model_number == 64 and info.serial_number == "C0000000000000"
    st = await cam.get_state()
    assert st.status[70] == 45 and st.settings[2] == 39
    schema = await cam.get_schema()
    assert 2 in schema.settings
    media = await cam.get_media_list()
    assert len(media) == 2
    assert await cam.get_last_captured() == "100GOPRO/GS010010.360"


async def test_actions_build_expected_urls(camera):
    cam, calls, _ = camera
    await cam.set_setting(2, 31)
    await cam.shutter(True)
    await cam.locate(True)
    await cam.tag_moment()
    assert "/gopro/media/hilight/moment" in calls
    assert "/gopro/camera/setting?setting=2&option=31" in calls
    assert "/gopro/camera/shutter/start" in calls
    assert "/gp/gpControl/command/system/locate?p=1" in calls


async def test_download_streams(camera):
    cam, _, _ = camera
    data = b"".join([c async for c in cam.download("100GOPRO/GS010010.360")])
    assert len(data) == 100_000


async def test_controller_unavailable(camera):
    cam, _, state = camera
    state["broken"] = True
    with pytest.raises(GoProControllerUnavailableError):
        await cam.get_info()


async def test_errors(camera):
    cam, _, _ = camera
    with pytest.raises(GoProCommandError):
        await cam.request("/nope")
    with pytest.raises(GoProCommandError):
        await cam.request("/gopro/camera/control/wired_usb", {"p": 1})
    with pytest.raises(GoProAuthError):
        await cam.request("/gopro/secure")


async def test_unreachable():
    cam = GoProHttp("127.0.0.1", port=1, ssl=False, timeout=2)
    with pytest.raises(GoProConnectionError):
        await cam.get_info()
    await cam.close()


async def test_retries_once_after_disconnect():
    hits = {"n": 0}

    async def handler(request: web.Request) -> web.StreamResponse:
        hits["n"] += 1
        if hits["n"] == 1:
            request.transport.close()  # what a stale keep-alive connection looks like
            return web.Response()
        assert request.headers.get("Connection") == "close"
        return web.json_response(INFO)

    app = web.Application()
    app.router.add_get("/gopro/camera/info", handler)
    server = TestServer(app)
    await server.start_server()
    cam = GoProHttp("127.0.0.1", port=server.port, ssl=False)
    try:
        assert (await cam.get_info()).model_name == "MAX2"
        assert hits["n"] == 2
    finally:
        await cam.close()
        await server.close()


async def test_ssl_context_injection():
    import ssl

    ctx = ssl.create_default_context()
    cam = GoProHttp("10.0.0.1", ssl_context=ctx)
    assert cam.ssl_context is ctx and cam.base_url == "https://10.0.0.1"


async def test_firmware_catalog_timeout_is_wrapped(monkeypatch):
    import pygopro.firmware as fw

    class Boom:
        def get(self, *a, **k):
            raise TimeoutError

        async def close(self):
            return None

    with pytest.raises(GoProConnectionError):
        await fw.fetch_catalog(Boom())
