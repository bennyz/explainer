"""Optional localhost server: serves index.html and saves feedback.json.

Only binds 127.0.0.1. Writes are accepted only from the page itself (Host and
Origin must match), so other websites cannot write into the folder.
"""

from __future__ import annotations

import http.server
import json
import os
import socketserver
import sys
import threading
from typing import Callable

MAX_BODY = 2 * 1024 * 1024


def serve(folder: str, rebuild: Callable[[], str | None], port: int = 0, on_ready: Callable[[str], None] | None = None) -> None:
    index = os.path.join(folder, "index.html")
    src = os.path.join(folder, "explainer.md")
    fb = os.path.join(folder, "feedback.json")
    lock = threading.Lock()

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "explainer"

        def log_message(self, fmt, *args):  # quiet
            pass

        def _host_ok(self) -> bool:
            host = self.headers.get("Host", "")
            return host in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}")

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                with lock:
                    err = None
                    if os.path.exists(src) and (not os.path.exists(index) or os.path.getmtime(src) > os.path.getmtime(index)):
                        err = rebuild()
                if err:
                    page = f"<!doctype html><meta charset=utf-8><title>Build failed</title><pre style='font:14px/1.5 monospace;padding:24px;white-space:pre-wrap'>{_esc(err)}</pre>"
                    return self._send(500, page.encode(), "text/html; charset=utf-8")
                with open(index, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if path == "/__explainer/feedback":
                data = b'{"items": []}'
                if os.path.exists(fb):
                    with open(fb, "rb") as f:
                        data = f.read()
                return self._send(200, data, "application/json")
            return self._send(404, b"not found", "text/plain")

        def do_PUT(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            origin = self.headers.get("Origin")
            if origin and origin not in (f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"):
                return self._send(403, b"forbidden", "text/plain")
            if self.path != "/__explainer/feedback":
                return self._send(404, b"not found", "text/plain")
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self._send(415, b"json only", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY:
                return self._send(413, b"too large", "text/plain")
            try:
                payload = json.loads(self.rfile.read(n))
                assert isinstance(payload, dict) and isinstance(payload.get("items"), list)
            except Exception:
                return self._send(400, b"bad json", "text/plain")
            tmp = fb + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            os.replace(tmp, fb)
            return self._send(200, b'{"ok": true}', "application/json")

    class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    httpd = Server(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{httpd.server_port}/"
    with open(os.path.join(folder, ".serve-url"), "w") as f:
        f.write(url + "\n")
    if on_ready:
        on_ready(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        httpd.server_close()


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
