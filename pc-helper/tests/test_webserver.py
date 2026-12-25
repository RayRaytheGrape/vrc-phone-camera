"""The web page's server, talked to the way a browser does."""

import argparse
import asyncio
import json

import aiohttp
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from test_placement import free_port

from vrc_phone_camera import webserver
from vrc_phone_camera.helper import Helper
from vrc_phone_camera.version import version


def serve(check, tmp_path, monkeypatch):
    monkeypatch.setattr(webserver, "data_dir", lambda: tmp_path)
    helper = Helper(argparse.Namespace(vrc_host="127.0.0.1", vrc_port=free_port(), pose_format="auto", scale=1,
                                       smoothing=0, phone_port=0, verbose=False, pictures=tmp_path))
    port, secure = free_port(), free_port()

    async def run():
        server = webserver.WebServer(helper, port, secure)
        task = asyncio.create_task(server.run())
        await asyncio.wait_for(server.ready.wait(), 10)
        try:
            async with aiohttp.ClientSession(f"http://127.0.0.1:{port}") as http:
                await check(helper, http, secure)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


def test_pages_and_photos(tmp_path, monkeypatch):
    (tmp_path / "new one.png").write_bytes(b"new")
    (tmp_path / "old.png").write_bytes(b"old")

    async def check(helper, http, secure):
        for path, kind in (("/", "text/html"), ("/pc", "text/html"), ("/app.js", "text/javascript"),
                           ("/style.css", "text/css"), ("/qr.svg", "image/svg+xml"), ("/icon-192.png", "image/png")):
            async with http.get(path) as r:
                assert r.status == 200 and r.content_type == kind, path
        async with http.get(f"https://127.0.0.1:{secure}/", ssl=False) as r:
            assert r.status == 200
        async with http.get("/api/state") as r:
            assert (await r.json())["version"] == version() != "dev"
        helper.photo_paths.add("/new%20one.png")
        for path, status in (("/photos/new%20one.png", 200), ("/photos/old.png", 404), ("/photos/..%2Fold.png", 404)):
            async with http.get(path) as r:
                assert r.status == status, path

    serve(check, tmp_path, monkeypatch)


def test_control_from_a_browser(tmp_path, monkeypatch):
    async def check(helper, http, secure):
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        channel, answers = pc.createDataChannel("commands"), asyncio.Queue()
        channel.on("open", lambda: channel.send(json.dumps({"t": "hello", "id": "me", "name": "Test"})))
        channel.on("message", lambda m: answers.put_nowait(json.loads(m)))
        await pc.setLocalDescription(await pc.createOffer())
        offer = pc.localDescription.sdp
        async with http.post("/control", data=offer, headers={"Origin": "http://elsewhere.example"}) as r:
            assert r.status == 403             # other websites can't control the camera
        async with http.post("/control", data=offer) as r:
            assert r.status == 200
            await pc.setRemoteDescription(RTCSessionDescription(await r.text(), "answer"))
        assert (await asyncio.wait_for(answers.get(), 10))["t"] == "status"
        assert [k.name for k in helper.live_links()] == ["Test"]
        await asyncio.wait([asyncio.ensure_future(pc.close())], timeout=1)  # can hang on Windows

    serve(check, tmp_path, monkeypatch)


def test_certificate_is_kept_until_the_address_changes(tmp_path):
    first = webserver.certificate(tmp_path, ["192.168.1.5"])[0].read_bytes()
    assert webserver.certificate(tmp_path, ["192.168.1.5"])[0].read_bytes() == first
    assert webserver.certificate(tmp_path, ["192.168.1.6"])[0].read_bytes() != first
