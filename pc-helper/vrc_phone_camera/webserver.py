"""The PC app's web server. One port has everything:

  http://<pc>:8889/       the phone app, for any browser
  http://<pc>:8889/pc     setup page with a QR code, opened on the PC at start
  http://<pc>:8889/vrc    the live video (see streamer.py)
  https://<pc>:8890/      the same pages again, because browsers only let a page feel the
                          phone tilt over https. The certificate is made on this PC, so
                          the browser warns about it once.

Browsers control the camera over a WebRTC data channel. It carries the same JSON
messages as the phone apps' UDP link, and like UDP it never waits for lost packets.
"""

from __future__ import annotations

import asyncio
import datetime
import io
import ipaddress
import itertools
import logging
import os
import socket
import ssl
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, unquote

from aiohttp import web
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

from .version import version

if TYPE_CHECKING:
    from .helper import Helper
    from .streamer import Streamer

log = logging.getLogger("web")
WEB = Path(__file__).with_name("web")
# Windows can have .js registered as plain text, so don't ask it.
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png",
         ".webmanifest": "application/manifest+json"}


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    folder = Path(base) / "VRCPhoneCamera" if base else Path.home() / ".vrc-phone-camera"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def local_ips() -> list[str]:
    """This PC's addresses on the network, the most likely one first."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))  # no packet is sent
            found.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        found += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [ip for ip in dict.fromkeys(found) if not ip.startswith(("127.", "169.254."))] or ["127.0.0.1"]


def certificate(folder: Path, ips: list[str]) -> tuple[Path, Path]:
    """A self-made certificate for this PC. Kept, so the phone only has to accept it once,
    and made again when it runs out or the PC gets another address."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    cert_file, key_file = folder / "cert.pem", folder / "key.pem"
    now = datetime.datetime.now(datetime.timezone.utc)
    want = {ipaddress.ip_address(ip) for ip in [*ips, "127.0.0.1"]}
    try:
        old = x509.load_pem_x509_certificate(cert_file.read_bytes())
        names = old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        has = set(names.get_values_for_type(x509.IPAddress))
        if key_file.is_file() and want <= has and old.not_valid_after_utc > now + datetime.timedelta(days=14):
            return cert_file, key_file
        want |= has  # keep the old addresses, for PCs that switch between networks
    except (OSError, ValueError, x509.ExtensionNotFound):
        pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "VRC Phone Camera on " + socket.gethostname()[:40])])
    names = [x509.IPAddress(ip) for ip in sorted(want, key=str)[:50]] + [x509.DNSName("localhost")]
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=397))  # phones refuse longer ones
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_file, key_file


class WebServer:
    def __init__(self, helper: Helper, port: int = 8889, secure_port: int = 8890,
                 streamer: Streamer | None = None, open_page: bool = False) -> None:
        self.helper, self.port, self.secure_port, self.streamer = helper, port, secure_port, streamer
        self.open_page = open_page
        self.secure = False
        self.pcs: set[RTCPeerConnection] = set()
        self.count = itertools.count(1)
        self.ready = asyncio.Event()

    # ---------- pages ----------
    def asset(self, path: Path):
        body, kind = path.read_bytes(), TYPES[path.suffix]

        async def handle(request: web.Request) -> web.Response:
            # no-cache: after an update, phones must not keep showing the old app.
            return web.Response(body=body, headers={"Cache-Control": "no-cache", "Content-Type": kind + (
                "; charset=utf-8" if kind.startswith("text") else "")})
        return handle

    async def state(self, request: web.Request) -> web.Response:
        """Everything the setup page shows."""
        h, video = self.helper, self.streamer
        return web.json_response({
            "app": "vrc-phone-camera", "version": version(), "ips": local_ips(), "port": self.port,
            "secure_port": self.secure_port if self.secure else None,
            "video": video.source.status if video else "off",
            "video_ok": bool(video and video.source.live),
            "devices": [{"name": k.name, "driving": k.device == h.driver} for k in {k.device: k for k in h.live_links()}.values()],
            **{k: v for k, v in h.state().items() if k in ("osc", "vrchat", "calibrated")},
        }, headers={"Cache-Control": "no-store"})

    async def qr(self, request: web.Request) -> web.Response:
        import segno
        ip = request.query.get("ip")
        ips = local_ips()
        out = io.BytesIO()
        segno.make(f"http://{ip if ip in ips else ips[0]}:{self.port}/", error="m").save(
            out, kind="svg", border=2, dark="#140f33", light="#ffffff", xmldecl=False, svgns=True)
        return web.Response(body=out.getvalue(), content_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    async def photo(self, request: web.Request) -> web.StreamResponse:
        # Only photos taken while the app runs, the same list the phone apps get.
        rel = unquote(request.match_info["path"])
        if "/" + quote(rel) not in self.helper.photo_paths:
            raise web.HTTPNotFound()
        return web.FileResponse(Path(self.helper.args.pictures) / rel)

    # ---------- control ----------
    async def control(self, request: web.Request) -> web.Response:
        origin = request.headers.get("Origin", "")
        if origin and origin.split("://")[-1] != request.host:
            raise web.HTTPForbidden(text="Only this app's own pages can control the camera")
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))  # home network only, no outside servers
        self.pcs.add(pc)
        address = f"web:{next(self.count)}"
        loop = asyncio.get_running_loop()

        channels: dict = {}

        def push(text: str) -> None:
            channel = channels.get("commands")
            if channel and channel.readyState == "open":
                channel.send(text)

        def send(data: bytes) -> None:  # called from any thread
            loop.call_soon_threadsafe(push, data.decode())

        @pc.on("datachannel")
        def on_channel(channel) -> None:
            channels[channel.label] = channel

            @channel.on("message")
            def on_message(data) -> None:
                self.helper.receive(data, address, send, "Browser")

        @pc.on("connectionstatechange")
        async def on_state() -> None:
            if pc.connectionState in ("failed", "closed"):
                self.helper.drop_link(address)
                self.pcs.discard(pc)
                await pc.close()

        await pc.setRemoteDescription(RTCSessionDescription(sdp=await request.text(), type="offer"))
        await pc.setLocalDescription(await pc.createAnswer())
        return web.Response(text=pc.localDescription.sdp, content_type="application/sdp")

    # ---------- running ----------
    async def run(self) -> None:
        app = web.Application()
        app.router.add_get("/", self.asset(WEB / "index.html"))
        app.router.add_get("/pc", self.asset(WEB / "pc.html"))
        for file in WEB.iterdir():
            if file.suffix in TYPES and file.suffix != ".html":
                app.router.add_get("/" + file.name, self.asset(file))
        app.router.add_get("/api/state", self.state)
        app.router.add_get("/qr.svg", self.qr)
        app.router.add_get("/photos/{path:.+}", self.photo)
        app.router.add_post("/control", self.control)
        if self.streamer:
            try:
                await self.streamer.start(app)
            except RuntimeError as e:  # no working video encoder: everything else still works
                log.error("No video: %s", e)
                self.streamer = None
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", self.port).start()
        await self.start_secure(runner)
        log.info("Phones and browsers: open http://%s:%d", local_ips()[0], self.port)
        self.ready.set()
        if self.open_page:
            await asyncio.get_running_loop().run_in_executor(None, webbrowser.open, f"http://127.0.0.1:{self.port}/pc")
        try:
            await asyncio.Event().wait()
        finally:
            if self.pcs:  # on Windows, closing can hang
                await asyncio.wait([asyncio.ensure_future(pc.close()) for pc in self.pcs], timeout=1)
            await runner.cleanup()

    async def start_secure(self, runner: web.AppRunner) -> None:
        if not self.secure_port:
            return
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*certificate(data_dir(), local_ips()))
            await web.TCPSite(runner, "0.0.0.0", self.secure_port, ssl_context=ctx).start()
            self.secure = True
        except Exception as e:  # noqa: BLE001 - only tilt control in browsers needs it
            log.warning("No https page, so no tilt control in browsers (%s)", e)
