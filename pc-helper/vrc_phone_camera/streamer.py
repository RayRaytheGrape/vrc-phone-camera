"""Built-in low-latency video streamer (replaces OBS + MediaMTX).

VRChat camera --Spout--> SpoutSource --> H.264 (GPU if available) --WebRTC--> phone

The phone (or a PC browser) connects with WHEP: POST /<path>/whep with an SDP
offer. Same URL scheme as MediaMTX, so the app works with either.
"""

from __future__ import annotations

import asyncio
import fractions
import logging
import threading
import time
from typing import Iterator

import av
import numpy as np
from aiohttp import web
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from aiortc import rtcrtpsender
from aiortc.codecs import h264 as aiortc_h264

log = logging.getLogger("stream")

# ---------------------------------------------------------------- sources


class FrameSource:
    """Holds the newest frame. Subclasses fill it from a thread."""

    def __init__(self) -> None:
        self._frame: np.ndarray | None = None
        self._seq = 0
        self._cond = threading.Condition()
        self._at = -10.0
        self.sender = ""  # Spout's name for the program the pictures come from
        self.status = "starting"

    @property
    def live(self) -> bool:
        """Pictures are coming in right now."""
        return time.perf_counter() - self._at < 2

    def publish(self, frame: np.ndarray) -> None:
        with self._cond:
            self._at = time.perf_counter()
            self._frame = frame
            self._seq += 1
            self._cond.notify_all()

    def wait_newer(self, seq: int, timeout: float) -> tuple[int, np.ndarray | None]:
        with self._cond:
            self._cond.wait_for(lambda: self._seq != seq, timeout)
            return self._seq, self._frame

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True, name=type(self).__name__).start()

    def run(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


class TestPatternSource(FrameSource):
    """Moving test image, for checking the stream without VRChat."""

    def __init__(self, width: int = 1280, height: int = 720, fps: int = 60) -> None:
        super().__init__()
        self.w, self.h, self.fps = width, height, fps

    def run(self) -> None:
        self.status = "test pattern"
        y, x = np.mgrid[0 : self.h, 0 : self.w]
        base = np.zeros((self.h, self.w, 4), np.uint8)
        base[..., 0] = (x * 255 // self.w).astype(np.uint8)
        base[..., 1] = (y * 255 // self.h).astype(np.uint8)
        base[..., 3] = 255
        t0 = time.perf_counter()
        n = 0
        while True:
            f = base.copy()
            # A white bar sweeping left to right makes delay easy to eyeball.
            pos = int((time.perf_counter() - t0) * 400) % self.w
            f[:, max(0, pos - 20) : pos, :3] = 255
            self.publish(f)
            n += 1
            time.sleep(max(0.0, t0 + n / self.fps - time.perf_counter()))


class SpoutSource(FrameSource):
    """Reads VRChat's camera feed from Spout (Windows only)."""

    def __init__(self, sender: str = "", flip: bool = False) -> None:
        super().__init__()
        self.want = sender
        self.flip = flip

    def run(self) -> None:
        try:
            import SpoutGL
            from SpoutGL.enums import GL_RGBA
        except ImportError:
            self.status = "SpoutGL not installed (pip install SpoutGL)"
            log.error(self.status)
            return
        with SpoutGL.SpoutReceiver() as rx:
            if self.want:
                rx.setReceiverName(self.want)
            try:
                senders = rx.getSenderList()
                log.info("Spout senders found: %s", senders or "none yet")
            except Exception:  # noqa: BLE001 - optional info only
                pass
            buf: np.ndarray | None = None
            self.status = "waiting for VRChat Spout stream"
            last_wait_log = 0.0
            while True:
                ok = rx.receiveImage(buf, GL_RGBA, self.flip, 0)
                if not ok:
                    if time.time() - last_wait_log > 10:
                        log.info("Waiting for Spout... turn on Stream mode / Spout in the VRChat camera")
                        last_wait_log = time.time()
                    self.status = "waiting for VRChat Spout stream"
                    time.sleep(0.05)
                    continue
                if rx.isUpdated() or buf is None:
                    w, h = rx.getSenderWidth(), rx.getSenderHeight()
                    if w == 0 or h == 0:
                        continue
                    buf = np.zeros((h, w, 4), np.uint8)
                    self.sender = str(rx.getSenderName() or "")
                    log.info("Spout connected: %s %dx%d", self.sender, w, h)
                    self.status = f"Spout {w}x{h}"
                    continue
                if rx.isFrameNew():
                    self.publish(buf.copy())
                # Poll at up to ~120 Hz. Spout has no reliable "frame ready" wait
                # unless the sender enables frame sync.
                time.sleep(0.008)


# ---------------------------------------------------------------- encoder

# Faster encoders first. Each is tried once; the first that opens is used.
ENCODERS: list[tuple[str, dict[str, str]]] = [
    ("h264_nvenc", {"preset": "p1", "tune": "ull", "zerolatency": "1", "rc": "cbr",
                    "bf": "0", "delay": "0", "profile": "baseline", "forced-idr": "1"}),
    ("h264_amf", {"usage": "ultralowlatency", "quality": "speed", "rc": "cbr",
                  "bf": "0", "profile": "constrained_baseline"}),
    ("h264_qsv", {"preset": "veryfast", "low_power": "1", "async_depth": "1", "bf": "0",
                  "profile": "baseline"}),
    ("libx264", {"preset": "ultrafast", "tune": "zerolatency", "level": "42"}),
]

_chosen: tuple[str, dict[str, str]] | None = None


def pick_encoder(prefer: str = "auto") -> tuple[str, dict[str, str]]:
    global _chosen
    if _chosen:
        return _chosen
    candidates = ENCODERS if prefer == "auto" else [e for e in ENCODERS if e[0] == prefer] or ENCODERS
    for name, opts in candidates:
        try:
            c = av.CodecContext.create(name, "w")
            c.width, c.height, c.pix_fmt = 256, 144, "yuv420p"
            c.time_base = fractions.Fraction(1, 60)
            c.options = dict(opts)
            c.open()
            list(c.encode(av.VideoFrame(256, 144, "yuv420p")))
            _chosen = (name, opts)
            log.info("Video encoder: %s", name)
            return _chosen
        except Exception as e:  # noqa: BLE001 - try the next one
            log.debug("encoder %s unavailable: %s", name, e)
    raise RuntimeError("No H.264 encoder available")


class FastH264Encoder(aiortc_h264.H264Encoder):
    """aiortc's H.264 encoder, but using the GPU when possible, with no B-frames,
    a higher bitrate range for home Wi-Fi, and fewer encoder restarts."""

    min_bitrate = 2_000_000
    max_bitrate = 12_000_000
    start_bitrate = 6_000_000

    def __init__(self) -> None:
        super().__init__()
        self._last_reset = 0.0
        self._rate = self.start_bitrate
        self._wanted = self.start_bitrate   # what the receiver's estimate (REMB) asks for
        self.cap = self.max_bitrate          # lowered by LossController on a weak signal

    @property
    def target_bitrate(self) -> int:
        return self._rate

    @target_bitrate.setter
    def target_bitrate(self, bitrate: int) -> None:
        self._wanted = bitrate
        self._apply()

    def set_cap(self, cap: int) -> None:
        self.cap = max(self.min_bitrate, min(cap, self.max_bitrate))
        self._apply()

    def _apply(self) -> None:
        self._rate = max(self.min_bitrate, min(self._wanted, self.cap, self.max_bitrate))

    def _encode_frame(self, frame: av.VideoFrame, force_keyframe: bool) -> Iterator[bytes]:
        c = self.codec
        now = time.monotonic()
        # Restarting the encoder costs a full keyframe (a big burst that can stall
        # weak Wi-Fi), so a bitrate change only restarts it now and then.
        if c and (frame.width != c.width or frame.height != c.height
                  or (abs(self._rate - c.bit_rate) / c.bit_rate > 0.3 and now - self._last_reset > 8.0)):
            self.reset()
            self._last_reset = now
        frame.pict_type = av.video.frame.PictureType.I if force_keyframe else av.video.frame.PictureType.NONE
        if self.codec is None:
            name, opts = pick_encoder()
            if frame.width * frame.height > 1_500_000 and self._wanted < 8_000_000 and self.cap >= self.max_bitrate:
                self._wanted = 10_000_000  # 1080p needs more bits to look sharp
                self._apply()
            c = av.CodecContext.create(name, "w")
            c.width, c.height = frame.width, frame.height
            c.bit_rate = self._rate
            c.pix_fmt = "yuv420p"
            c.framerate = fractions.Fraction(60, 1)
            c.time_base = fractions.Fraction(1, 60)
            c.gop_size = 120
            c.max_b_frames = 0
            # Small VBV buffer (~2 frames): every frame stays about the same size, so a
            # sudden full-picture change (zooming, fast turns) doesn't send a burst of
            # oversized frames that Wi-Fi drops (= freezes and smearing).
            vbv = max(self._rate * 2 // 60, 50_000)
            c.options = {**opts, "maxrate": str(self._rate), "bufsize": str(vbv)}
            if name == "libx264":
                c.profile = "Baseline"
            self.codec = c
        data = b"".join(bytes(p) for p in self.codec.encode(frame))
        if data:
            yield from self._split_bitstream(data)


def install_encoder() -> None:
    original = rtcrtpsender.get_encoder

    def get_encoder(codec):
        if codec.mimeType.lower() == "video/h264":
            return FastH264Encoder()
        return original(codec)

    rtcrtpsender.get_encoder = get_encoder


# ---------------------------------------------------------------- track


def fit_size(src_w: int, src_h: int, box: tuple[int, int] | None) -> tuple[int, int]:
    """Scale (src_w, src_h) to fit the box, keeping the shape. The box is
    turned to match the source, so portrait video gets a portrait box.
    Never upscales. Sizes are even, as H.264 needs."""
    if box is None:
        w, h = src_w, src_h
    else:
        bw, bh = (max(box), min(box)) if src_w >= src_h else (min(box), max(box))
        k = min(1.0, bw / src_w, bh / src_h)
        w, h = round(src_w * k), round(src_h * k)
    return max(2, w - w % 2), max(2, h - h % 2)


def auto_box(encoder: str) -> tuple[int, int]:
    """1080p when a graphics-card encoder is available, else 720p to spare the CPU."""
    return (1280, 720) if encoder == "libx264" else (1920, 1080)


class VideoOptions:
    """Live settings shared with the camera-control side."""

    def __init__(self, portrait_mode: str = "crop") -> None:
        self.portrait = False            # the phone is in portrait
        self.portrait_mode = portrait_mode  # crop | rotate-cw | rotate-ccw | off
        self.box: tuple[int, int] | None = None  # set by the phone: 720p for "Fastest", else the default


def shape_for_phone(arr: np.ndarray, opts: VideoOptions | None) -> np.ndarray:
    """Make the picture vertical when the phone is in portrait.

    VRChat's Spout feed may stay landscape when its camera is set to portrait.
    'crop' keeps the centre 9:16 strip (matches a portrait framing); the rotate
    modes are for a feed that arrives turned on its side."""
    if not opts or not opts.portrait or opts.portrait_mode == "off":
        return arr
    h, w = arr.shape[:2]
    if h >= w:
        return arr  # already vertical
    if opts.portrait_mode == "rotate-cw":
        return np.ascontiguousarray(np.rot90(arr, k=-1))
    if opts.portrait_mode == "rotate-ccw":
        return np.ascontiguousarray(np.rot90(arr, k=1))
    cw = int(h * 9 / 16) & ~1
    x0 = (w - cw) // 2
    return np.ascontiguousarray(arr[:, x0 : x0 + cw])


class SourceTrack(VideoStreamTrack):
    def __init__(self, source: FrameSource, size: tuple[int, int] | None, max_fps: int,
                 opts: VideoOptions | None = None) -> None:
        super().__init__()
        self.opts = opts
        self.source = source
        self.size = size
        self.min_interval = 1.0 / max_fps
        self._seq = 0
        self._t0: float | None = None
        self._last = 0.0

    async def recv(self) -> av.VideoFrame:
        loop = asyncio.get_running_loop()
        while True:
            seq, arr = await loop.run_in_executor(None, self.source.wait_newer, self._seq, 1.0)
            if arr is not None:
                break
        self._seq = seq
        now = time.perf_counter()
        wait = self._last + self.min_interval - now
        if wait > 0:
            await asyncio.sleep(wait)
            now = time.perf_counter()
        self._last = now
        if self._t0 is None:
            self._t0 = now
        frame = av.VideoFrame.from_ndarray(shape_for_phone(arr, self.opts), format="rgba")
        box = self.opts.box if self.opts and self.opts.box else self.size
        w, h = fit_size(frame.width, frame.height, box)
        frame = frame.reformat(width=w, height=h, format="yuv420p")
        frame.pts = int((now - self._t0) * 90000)
        frame.time_base = fractions.Fraction(1, 90000)
        return frame


# ---------------------------------------------------------------- server

PLAYER_HTML = """<!DOCTYPE html><html><head><meta name=viewport content="width=device-width">
<style>html,body{margin:0;height:100%;background:#000}video{width:100%;height:100%;object-fit:contain}</style>
</head><body><video id=v autoplay playsinline muted></video><script>
(async()=>{const pc=new RTCPeerConnection();pc.addTransceiver('video',{direction:'recvonly'});
pc.ontrack=e=>{try{e.receiver.jitterBufferTarget=0}catch(_){};document.getElementById('v').srcObject=e.streams[0]};
await pc.setLocalDescription(await pc.createOffer());
await new Promise(r=>{if(pc.iceGatheringState==='complete')r();pc.onicegatheringstatechange=()=>pc.iceGatheringState==='complete'&&r();setTimeout(r,1000)});
const res=await fetch(location.pathname.replace(/\\/$/,'')+'/whep',{method:'POST',headers:{'Content-Type':'application/sdp'},body:pc.localDescription.sdp});
await pc.setRemoteDescription({type:'answer',sdp:await res.text()});})();
</script></body></html>"""

CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST, OPTIONS, DELETE",
    "Access-Control-Allow-Headers": "Content-Type",
}


def only_h264(sdp: str) -> str:
    """Drop non-H.264 video codecs from an offer so the answer must pick H.264.
    (aiortc ignores codec preferences when answering.)"""
    import re

    lines = sdp.splitlines()
    drop: set[str] = set()
    for ln in lines:
        m = re.match(r"a=rtpmap:(\d+) (VP8|VP9|AV1|AV1X|H265)/", ln, re.I)
        if m:
            drop.add(m.group(1))
    for ln in lines:
        m = re.match(r"a=fmtp:(\d+) apt=(\d+)", ln)
        if m and m.group(2) in drop:
            drop.add(m.group(1))
    out = []
    for ln in lines:
        if ln.startswith("m=video"):
            parts = ln.split(" ")
            ln = " ".join(parts[:3] + [pt for pt in parts[3:] if pt not in drop])
        m = re.match(r"a=(rtpmap|fmtp|rtcp-fb):(\d+)", ln)
        if m and m.group(2) in drop:
            continue
        out.append(ln)
    return "\r\n".join(out) + "\r\n"


class LossController:
    """Weak-Wi-Fi protection. Once a second, read how many packets the phone
    reports lost and lower the bitrate (and frame rate) when it's losing them,
    then creep back up when the signal is clean. Lost packets mean frozen or
    smeared video, and a flooded Wi-Fi link also delays the camera-control
    packets, which can make the VRChat camera stutter."""

    def __init__(self, pc: RTCPeerConnection, sender, track: "SourceTrack", max_fps: int) -> None:
        self.pc, self.sender, self.track, self.max_fps = pc, sender, track, max_fps
        self.cap: int | None = None
        self.clean = 0
        self.last_lost: int | None = None
        self.last_sent: int | None = None

    def encoder(self):
        return getattr(self.sender, "_RTCRtpSender__encoder", None)

    @staticmethod
    def step(cap: int, loss: float, clean: int, lo: int, hi: int) -> tuple[int, int]:
        """Return (new cap, new clean-seconds count) for one second of stats."""
        if loss > 0.10:
            return max(lo, int(cap * 0.6)), 0
        if loss > 0.03:
            return max(lo, int(cap * 0.8)), 0
        clean += 1
        if clean >= 3 and loss < 0.01:
            return min(hi, int(cap * 1.1)), clean
        return cap, clean

    async def run(self) -> None:
        while self.pc.connectionState not in ("failed", "closed"):
            await asyncio.sleep(1.0)
            enc = self.encoder()
            if not isinstance(enc, FastH264Encoder):
                continue
            if self.cap is None:
                self.cap = enc.cap
            try:
                stats = await self.sender.getStats()
            except Exception:  # noqa: BLE001
                continue
            lost = sent = None
            for st in stats.values():
                if st.type == "remote-inbound-rtp":
                    lost = st.packetsLost
                elif st.type == "outbound-rtp":
                    sent = st.packetsSent
            if lost is None or sent is None:
                continue
            if self.last_lost is not None and sent > self.last_sent:
                loss = max(0, lost - self.last_lost) / (sent - self.last_sent)
                new_cap, self.clean = self.step(self.cap, loss, self.clean, enc.min_bitrate, enc.max_bitrate)
                if new_cap != self.cap:
                    log.info("Weak signal guard: %.0f%% lost, bitrate cap %.1f Mbps", loss * 100, new_cap / 1e6)
                    self.cap = new_cap
                    enc.set_cap(new_cap)
                # Fewer, better frames beat many broken ones on a weak link.
                fps = self.max_fps if new_cap >= 5_000_000 else min(self.max_fps, 30)
                self.track.min_interval = 1.0 / fps
            self.last_lost, self.last_sent = lost, sent


class Streamer:
    def __init__(self, source: FrameSource, path: str = "vrc",
                 size: tuple[int, int] | None | str = "auto", max_fps: int = 60,
                 opts: VideoOptions | None = None) -> None:
        self.source, self.path, self.size, self.max_fps = source, path, size, max_fps
        self.opts = opts or VideoOptions()
        self.pcs: set[RTCPeerConnection] = set()

    async def whep(self, request: web.Request) -> web.Response:
        offer = await request.text()
        # A reconnecting phone leaves its old connection behind until it times
        # out, still encoding video. Close older viewers from the same device.
        # Browser tabs say which one they are, so two tabs don't close each other.
        viewer = request.query.get("viewer") or request.remote
        for old in [p for p in self.pcs if getattr(p, "_viewer", None) == viewer]:
            self.pcs.discard(old)
            # Don't wait for it: on Windows, closing can hang and would take the new video with it.
            self.closing = asyncio.ensure_future(old.close())
        pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))  # home network only, no outside servers
        pc._viewer = viewer  # type: ignore[attr-defined]
        self.pcs.add(pc)

        @pc.on("connectionstatechange")
        async def _state() -> None:
            log.info("Viewer %s: %s", request.remote, pc.connectionState)
            if pc.connectionState in ("failed", "closed"):
                await pc.close()
                self.pcs.discard(pc)

        await pc.setRemoteDescription(RTCSessionDescription(sdp=only_h264(offer), type="offer"))
        if pc not in self.pcs:
            raise web.HTTPConflict(text="This viewer has connected again meanwhile")
        track = SourceTrack(self.source, self.size, self.max_fps, self.opts)
        sender = pc.addTrack(track)
        await pc.setLocalDescription(await pc.createAnswer())
        asyncio.ensure_future(LossController(pc, sender, track, self.max_fps).run())
        return web.Response(status=201, text=pc.localDescription.sdp, content_type="application/sdp",
                            headers={**CORS, "Location": f"/{self.path}/whep"})

    async def options(self, request: web.Request) -> web.Response:
        return web.Response(status=204, headers=CORS)

    async def player(self, request: web.Request) -> web.Response:
        return web.Response(text=PLAYER_HTML, content_type="text/html")

    async def start(self, app: web.Application) -> None:
        """Start capturing and add the video's addresses to the web server."""
        install_encoder()
        name, _ = await asyncio.get_running_loop().run_in_executor(None, pick_encoder)
        if self.size == "auto":
            self.size = auto_box(name)
        log.info("Video size: up to %s", "source size" if self.size is None else "%dx%d" % self.size)
        self.source.start()
        app.router.add_post(f"/{self.path}/whep", self.whep)
        app.router.add_route("OPTIONS", f"/{self.path}/whep", self.options)
        app.router.add_get(f"/{self.path}", self.player)
