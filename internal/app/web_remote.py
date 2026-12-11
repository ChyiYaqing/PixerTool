"""Zero-dependency HTTP remote control and live e-ink preview server.

Serves the latest rendered 1872x1404 framebuffer as an 8-bit grayscale PNG,
exposes controller telemetry via JSON, and accepts page/refresh commands over
HTTP POST so the e-ink app can be controlled interactively from any browser
or script in both ``--sim`` and ``--host`` modes.
"""

from __future__ import annotations

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

from pixer.hal import frame_to_png

from .state_machine import AppController, KeyEvent

__all__ = [
    "AppRemoteServer",
]

MAX_ACTION_BODY = 4096

_REMOTE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pixer E-Ink Remote</title>
<style>
  :root { color-scheme: light; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 1080px; margin: 20px auto; padding: 0 16px; background: #f5f5f3; color: #111; }
  header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; border-bottom: 2px solid #111; padding-bottom: 10px; margin-bottom: 14px; }
  h1 { font-size: 1.25rem; margin: 0; letter-spacing: 0.04em; }
  #meta { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; color: #444; }
  .bar { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; align-items: center; }
  button { border: 2px solid #111; background: #fff; color: #111; padding: 8px 14px; font-weight: 600; cursor: pointer; font-size: 0.9rem; }
  button:hover { background: #e8e8e4; }
  button.active { background: #111; color: #fff; }
  .city-form { display: inline-flex; gap: 6px; margin-left: auto; }
  .city-form input { border: 2px solid #111; background: #fff; color: #111; padding: 7px 10px; font-size: 0.9rem; width: 170px; }
  .frame-wrap { border: 2px solid #111; background: #fff; box-shadow: 4px 4px 0 #ccc; }
  img { display: block; width: 100%; height: auto; image-rendering: crisp-edges; }
  #err { color: #900; font-weight: 600; margin-top: 8px; min-height: 1.2em; }
</style>
</head>
<body>
<header>
  <h1>PIXER E-INK REMOTE</h1>
  <div id="meta">Loading...</div>
</header>
<div class="bar" id="controls">
  <button onclick="sendAction('prev')">Prev</button>
  <button onclick="sendAction('next')">Next</button>
  <button onclick="sendAction('refresh')">Full Refresh</button>
  <button onclick="sendAction('sync')">Sync Now</button>
  <span id="tabs"></span>
  <form class="city-form" onsubmit="event.preventDefault(); setCity();">
    <input id="cityInput" type="text" maxlength="80" placeholder="Weather city (e.g. Hangzhou)" aria-label="Weather city">
    <button type="submit">Set City</button>
  </form>
</div>
<div class="frame-wrap">
  <img id="preview" src="/frame.png" alt="Pixer live framebuffer preview">
</div>
<div id="err"></div>
<script>
let lastFlushCount = -1;
async function refreshStatus() {
  try {
    const res = await fetch('/api/status', { cache: 'no-store' });
    const s = await res.json();
    const bat = s.battery_pct === null ? '--' : s.battery_pct + '%';
    const city = s.city ? ' | City ' + s.city : '';
    const stale = s.stale ? ' [STALE]' : '';
    document.getElementById('meta').textContent =
      `Page ${s.page_index + 1}/${s.pages.length} (${s.page_id}) | ${s.time_hm} | Partial ${s.partial_count}/${s.full_refresh_every} | Rev #${s.revision} | Bat ${bat}${city}${stale}`;
    const cityInput = document.getElementById('cityInput');
    if (s.city && document.activeElement !== cityInput && !cityInput.dataset.dirty) {
      cityInput.value = s.city;
    }
    document.getElementById('err').textContent = s.last_error ? ('Flush error: ' + s.last_error) : '';
    const tabs = document.getElementById('tabs');
    tabs.innerHTML = s.pages.map(p =>
      `<button class="${p.index === s.page_index ? 'active' : ''}" onclick="sendAction('goto', { page: ${p.index} })">${p.index + 1}. ${p.title}</button>`
    ).join(' ');
    if (s.has_frame && s.flush_count !== lastFlushCount) {
      lastFlushCount = s.flush_count;
      document.getElementById('preview').src = '/frame.png?t=' + Date.now();
    }
  } catch (e) {
    document.getElementById('err').textContent = 'Disconnected from Pixer app';
  }
}
async function sendAction(action, extra) {
  const body = extra ? Object.assign({ action }, extra) : { action };
  const res = await fetch('/api/action', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    document.getElementById('err').textContent = err.error || ('Request failed: ' + res.status);
  }
  setTimeout(refreshStatus, 180);
}
async function setCity() {
  const input = document.getElementById('cityInput');
  const city = input.value.trim();
  if (!city) return;
  delete input.dataset.dirty;
  await sendAction('set_city', { city });
}
document.getElementById('cityInput').addEventListener('input', (e) => {
  e.target.dataset.dirty = '1';
});
refreshStatus();
setInterval(refreshStatus, 1500);
</script>
</body>
</html>
""".encode("utf-8")


def _make_handler(controller: AppController) -> type[BaseHTTPRequestHandler]:
    class RemoteHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_bytes(
            self,
            status: HTTPStatus,
            body: bytes,
            content_type: str,
        ) -> None:
            self.send_response(int(status))
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8")

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/":
                self._send_bytes(HTTPStatus.OK, _REMOTE_HTML, "text/html; charset=utf-8")
                return
            if path == "/api/status":
                self._send_json(HTTPStatus.OK, controller.snapshot())
                return
            if path == "/frame.png":
                frame = controller.last_frame
                if frame is None:
                    self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "no frame rendered yet"})
                    return
                png = frame_to_png(frame, frame="live")
                self._send_bytes(HTTPStatus.OK, png, "image/png")
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path != "/api/action":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid Content-Length"})
                return
            if length < 0 or length > MAX_ACTION_BODY:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "payload too large"})
                return
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON body"})
                return
            if not isinstance(body, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object"})
                return

            action = body.get("action")
            key_map = {
                "next": KeyEvent.NEXT_PAGE,
                "prev": KeyEvent.PREV_PAGE,
                "refresh": KeyEvent.REFRESH_FULL,
                "sync": KeyEvent.SYNC_NOW,
                "quit": KeyEvent.QUIT,
            }
            if action in key_map:
                controller.post_key(key_map[action])
                self._send_json(HTTPStatus.ACCEPTED, {"accepted": action})
                return
            if action == "goto":
                page = body.get("page")
                if isinstance(page, bool) or not isinstance(page, int):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "page must be an integer index"})
                    return
                try:
                    controller.post_goto_page(page)
                except IndexError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.ACCEPTED, {"accepted": "goto", "page": page})
                return
            if action == "set_city":
                city = body.get("city")
                if not isinstance(city, str) or not city.strip() or len(city.strip()) > 80:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "city must be a non-empty string (<= 80 chars)"},
                    )
                    return
                cleaned = city.strip()
                controller.post_set_city(cleaned)
                self._send_json(HTTPStatus.ACCEPTED, {"accepted": "set_city", "city": cleaned})
                return

            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"unknown action: {action!r}"})

    return RemoteHandler


class AppRemoteServer:
    """Thread-safe lifecycle wrapper around the stdlib HTTP remote server."""

    def __init__(
        self,
        controller: AppController,
        *,
        host: str = "127.0.0.1",
        port: int = 8080,
    ) -> None:
        self._controller = controller
        self._host = host
        self._requested_port = int(port)
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._requested_port

    @property
    def url(self) -> str:
        return f"http://{self._host}:{self.port}/"

    def start(self) -> None:
        if self._server is not None:
            return
        handler = _make_handler(self._controller)
        server = ThreadingHTTPServer((self._host, self._requested_port), handler)
        server.daemon_threads = True
        self._server = server
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.1},
            name="pixer-web-remote",
            daemon=True,
        )
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
