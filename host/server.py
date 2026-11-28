"""HTTP server: viewer page, /viewer-config.js, /check, /token-check, /ping
and the MJPEG /stream.

Request logging never prints a full session code or token. Every log line is
scrubbed (see ``scrub_log_text``) so only ``redact_code`` output can appear.
"""

import json
import logging
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from host import config
from host.capture import FrameHub
from host.limiter import AttemptLimiter
from host.session import (
    Session,
    audit,
    authorize_token,
    exchange_code,
    first_value,
    redact_code,
    scrub_log_text,
)
from host.sessionlog import SessionTracker

log = logging.getLogger("linkcast.http")

if getattr(sys, "frozen", False):
    # Packaged exe: PyInstaller unpacks bundled data to a temp folder.
    VIEWER_DIR = (Path(sys._MEIPASS) / "viewer").resolve()  # type: ignore[attr-defined]
else:
    VIEWER_DIR = (Path(__file__).resolve().parent.parent / "viewer").resolve()

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}

BOUNDARY = "frame"
_DISCONNECT_ERRORS = (
    BrokenPipeError,
    ConnectionResetError,
    ConnectionAbortedError,
    TimeoutError,
)


def resolve_static(url_path: str) -> Path | None:
    """Map a URL path to a file inside viewer/, or None. Blocks path traversal."""
    relative = unquote(url_path).lstrip("/") or "index.html"
    if "\x00" in relative or "\\" in relative or ":" in relative:
        return None
    candidate = (VIEWER_DIR / relative).resolve()
    if not candidate.is_relative_to(VIEWER_DIR) or not candidate.is_file():
        return None
    return candidate


class LinkCastServer(ThreadingHTTPServer):
    # One thread per request; daemon threads so a never-ending stream handler
    # cannot keep the process alive on shutdown.
    daemon_threads = True

    # On Windows SO_REUSEADDR (which allow_reuse_address enables) lets a second
    # process bind the SAME port as a running one, silently splitting traffic
    # or hijacking it. Windows does not need it to restart quickly. On other
    # systems it is the normal, safe way to avoid "address already in use".
    allow_reuse_address = os.name != "nt"

    def __init__(self, address: tuple[str, int], session: Session, hub: FrameHub):
        self.session = session
        self.hub = hub
        self.limiter = AttemptLimiter(
            config.ATTEMPT_LIMIT,
            config.ATTEMPT_WINDOW_SECONDS,
            config.ATTEMPT_LOCKOUT_SECONDS,
        )
        self.tracker = SessionTracker(config.SESSION_END_GRACE_SECONDS)
        self._last_sweep = 0.0
        super().__init__(address, Handler)

    def service_actions(self) -> None:
        # Called by serve_forever every poll interval; end idle sessions at
        # most once a second.
        now = time.monotonic()
        if now - self._last_sweep >= 1.0:
            self._last_sweep = now
            self.tracker.sweep()

    def handle_error(self, request, client_address) -> None:
        if isinstance(sys.exc_info()[1], _DISCONNECT_ERRORS):
            return  # viewer went away; nothing to report
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server: LinkCastServer
    server_version = "LinkCast"
    # Socket timeout so a stalled viewer cannot hold a thread forever.
    timeout = 15

    def log_message(self, format, *args) -> None:  # noqa: A002
        # Every log line in BaseHTTPRequestHandler (requests, errors) funnels
        # through here, and the request line contains "?code=...". Scrub it.
        log.info("%s - %s", self.client_address[0], scrub_log_text(format % args))

    # --- routing -----------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        parts = urlsplit(self.path)
        if parts.path == "/check":
            # The ONLY place a code is accepted; a good code returns a token.
            server = self.server
            ip = self.client_address[0]
            status, body = exchange_code(
                server.session, parts.query, ip, server.limiter
            )
            retry = server.limiter.retry_after(ip) if status == 429 else None
            self._send_text(status, body, retry_after=retry)
        elif parts.path == "/token-check":
            # Reconnect pre-check: 200 if the token is known, else 403.
            status, body = authorize_token(self.server.session, parts.query)
            self._send_text(status, body)
        elif parts.path == "/viewer-config.js":
            self._handle_viewer_config()
        elif parts.path == "/ping":
            # Code-free liveness probe for the viewer's watchdog. It must not
            # check the code, or an expired code would make a running viewer
            # think it was rejected.
            self._send_text(200, "ok")
        elif parts.path == "/stream":
            self._handle_stream(parts.query)
        else:
            self._handle_static(parts.path)

    # --- handlers ----------------------------------------------------------

    def _handle_viewer_config(self) -> None:
        settings = {
            "stallMinLoads": config.VIEWER_STALL_MIN_LOADS,
            "stallTimeoutMs": config.VIEWER_STALL_TIMEOUT_MS,
        }
        body = f"var LINKCAST_CONFIG = {json.dumps(settings)};".encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _handle_static(self, url_path: str) -> None:
        target = resolve_static(url_path)
        content_type = CONTENT_TYPES.get(target.suffix.lower()) if target else None
        if target is None or content_type is None:
            self._send_text(404, "Not found.")
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _handle_stream(self, query: str) -> None:
        # Needs a known token (not a code). Code expiry is irrelevant here, and
        # once open the stream runs until the viewer leaves or the agent stops.
        status, message = authorize_token(self.server.session, query)
        token = first_value(query, "token") or ""
        if status != 200:
            # Logged here but not for /token-check, which the viewer polls every
            # 2 s: a restarted agent gets one line per reconnecting display.
            audit.info(
                "rejected unknown token ip=%s token=%s***",
                self.client_address[0],
                redact_code(token),
            )
            self._send_text(status, message)
            return
        self.server.tracker.stream_opened(token, self.client_address[0])
        hub = self.server.hub
        self.send_response(200)
        self.send_header(
            "Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}"
        )
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Pragma", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        seq = 0
        try:
            while not hub.closed:
                item = hub.wait_next(seq, timeout=1.0)
                if item is None:
                    continue  # timeout (or shutdown): re-check hub.closed
                seq, jpeg = item
                header = (
                    f"--{BOUNDARY}\r\n"
                    "Content-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n"
                ).encode("ascii")
                self.wfile.write(header + jpeg + b"\r\n")
                self.wfile.flush()
        except _DISCONNECT_ERRORS:
            pass  # viewer closed the page or lost the network
        finally:
            self.server.tracker.stream_closed(token)

    # --- helpers -----------------------------------------------------------

    def _send_text(
        self, status: int, text: str, retry_after: int | None = None
    ) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        self.end_headers()
        self.wfile.write(body)
