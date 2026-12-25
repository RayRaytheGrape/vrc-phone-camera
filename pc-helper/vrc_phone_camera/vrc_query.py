"""Reads VRChat's live camera state through OSCQuery.

VRChat runs a small web server on 127.0.0.1 and announces it on the network
(service type _oscjson._tcp). Asking it for /usercamera returns the current value
of every camera setting, so the app can show the real zoom, mode, orientation
and so on without waiting for VRChat to report a change. It also tells us which
port VRChat listens on for OSC, in case it isn't the default 9000.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

log = logging.getLogger("vrchat")


def flatten(node: dict, out: dict[str, Any] | None = None) -> dict[str, Any]:
    """Turn an OSCQuery tree into {"/usercamera/Zoom": 45.0, ...}."""
    out = {} if out is None else out
    if "VALUE" in node and node.get("FULL_PATH"):
        v = node["VALUE"]
        if isinstance(v, list):
            v = v[0] if len(v) == 1 else v
        out[node["FULL_PATH"]] = v
    for child in (node.get("CONTENTS") or {}).values():
        if isinstance(child, dict):
            flatten(child, out)
    return out


class VRChatQuery:
    def __init__(self, on_values: Callable[[dict[str, Any]], None],
                 on_osc_port: Callable[[int], None] | None = None, interval: float = 1.0,
                 fast: Callable[[], bool] | None = None) -> None:
        self.on_values = on_values
        # When fast() is true (another app holds our OSC port and Follow is on),
        # also read the camera pose and avatar movement 20 times a second.
        self.fast = fast
        self.on_osc_port = on_osc_port
        self.interval = interval
        self.http_port: int | None = None
        self.running: bool | None = None  # None until VRChat has been found once
        self._zc = None

    # ---- discovery ----
    def start(self) -> None:
        try:
            from zeroconf import ServiceBrowser, Zeroconf
        except ImportError:
            log.info("zeroconf not installed; can't read VRChat's camera state")
            return

        query = self

        class Listener:
            def add_service(self, zc, type_, name):
                self._check(zc, type_, name)

            def update_service(self, zc, type_, name):
                self._check(zc, type_, name)

            def remove_service(self, zc, type_, name):
                if name.startswith("VRChat-Client"):
                    query.http_port, query.running = None, False

            def _check(self, zc, type_, name):
                if not name.startswith("VRChat-Client"):
                    return
                info = zc.get_service_info(type_, name, 2000)
                if info and info.port and info.port != query.http_port:
                    query.http_port, query.running = info.port, True
                    log.info("Found VRChat (OSCQuery port %d)", info.port)
                    query._read_host_info()

        self._zc = Zeroconf()
        ServiceBrowser(self._zc, "_oscjson._tcp.local.", Listener())
        threading.Thread(target=self._poll, daemon=True, name="vrchat-query").start()

    def _get(self, path: str) -> Any:
        url = f"http://127.0.0.1:{self.http_port}{path}"
        with urllib.request.urlopen(url, timeout=1.0) as r:  # noqa: S310 - local VRChat only
            return json.loads(r.read().decode("utf-8"))

    def read(self, path: str) -> dict[str, Any]:
        """Ask for one address right now. Empty if VRChat doesn't answer or doesn't have it."""
        if not self.http_port:
            return {}
        try:
            return flatten(self._get(path))
        except Exception:  # noqa: BLE001
            return {}

    def _read_host_info(self) -> None:
        try:
            info = self._get("/?HOST_INFO")
            port = int(info.get("OSC_PORT", 0))
            if port and self.on_osc_port:
                self.on_osc_port(port)
        except Exception as e:  # noqa: BLE001 - VRChat may be starting up
            log.debug("HOST_INFO failed: %s", e)

    FAST_PATHS = ("/usercamera/Pose", "/avatar/parameters/VelocityMagnitude", "/avatar/parameters/AngularY")

    def _poll(self) -> None:
        failures = 0
        last_full = 0.0
        while True:
            fast = bool(self.fast and self.fast())
            time.sleep(0.05 if fast else self.interval)
            if not self.http_port:
                continue
            if fast and time.monotonic() - last_full < self.interval:
                values = {}
                for path in self.FAST_PATHS:
                    try:
                        flatten(self._get(path), values)
                    except Exception:  # noqa: BLE001 - e.g. avatar without that parameter
                        pass
                if values:
                    self.on_values(values)
                continue
            last_full = time.monotonic()
            try:
                values = {**flatten(self._get("/usercamera")), **self.read("/avatar/eyeheight")}
                failures, self.running = 0, True
                if values:
                    self.on_values(values)
            except Exception as e:  # noqa: BLE001
                failures += 1
                if failures >= 5 and not isinstance(e, urllib.error.HTTPError):
                    self.running = False  # not even an error message: it has gone
                if failures == 5:
                    log.info("Can't read VRChat's camera state right now (%s)", e)
