"""Lets VRChat find this app and send it OSC on a port of its own.

Normally VRChat sends everything to port 9001, which only one program can have. When
another OSC app (SlimeVR, face tracking, ...) got there first, we announce ourselves
through OSCQuery instead: a tiny web server that says "I take /usercamera and
/avatar, on this port". VRChat looks for such apps on the PC and sends to each.
"""

from __future__ import annotations

import http.server
import json
import logging
import os
import socket
import threading

log = logging.getLogger("osc")


def _node(path: str, about: str, **children: dict) -> dict:
    node: dict = {"FULL_PATH": path, "ACCESS": 0, "DESCRIPTION": about}
    if children:
        node["CONTENTS"] = children
    return node


def tree() -> dict:
    return _node("/", "VRC Phone Camera",
                 usercamera=_node("/usercamera", "Camera state"),
                 avatar=_node("/avatar", "Avatar movement"))


def host_info(name: str, osc_port: int) -> dict:
    return {"NAME": name, "OSC_IP": "127.0.0.1", "OSC_PORT": osc_port, "OSC_TRANSPORT": "UDP",
            "EXTENSIONS": {"ACCESS": True, "CLIPMODE": False, "RANGE": True, "TYPE": True, "VALUE": True}}


def serve(name: str, osc_port: int) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            path, _, query = self.path.partition("?")
            node = tree()
            for part in filter(None, path.split("/")):
                node = node.get("CONTENTS", {}).get(part)
                if node is None:
                    return self.send_error(404)
            body = json.dumps(host_info(name, osc_port) if "HOST_INFO" in query else node).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="oscquery").start()
    return server


def announce(osc_port: int):
    """Start the web server and announce it to programs on this PC. Returns the Zeroconf
    object (keep it, close() it on exit), or None if that isn't possible."""
    try:
        from zeroconf import ServiceInfo, Zeroconf
    except ImportError:
        return None
    name = "VRCPhoneCamera-" + os.urandom(3).hex().upper()
    web = serve(name, osc_port)
    zc = Zeroconf()
    try:
        for kind, port in (("_oscjson._tcp", web.server_address[1]), ("_osc._udp", osc_port)):
            zc.register_service(ServiceInfo(f"{kind}.local.", f"{name}.{kind}.local.", port=port,
                                            addresses=[socket.inet_aton("127.0.0.1")],
                                            properties={"txtvers": "1"}, server=f"{name}.local."))
    except Exception as e:  # noqa: BLE001 - we can still read OSCQuery ourselves
        log.warning("Could not announce this app to VRChat (%s)", e)
        zc.close()
        web.shutdown()
        return None
    return zc
