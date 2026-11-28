"""One agent run as an object, shared by console mode and the window.

Every ``start()`` builds everything fresh (session, hub, capture, server), so
Stop then Start is a NEW run: new code, and old tokens no longer work.
"""

import threading
import time

from host import config
from host.capture import CaptureThread, FrameHub
from host.netinfo import find_lan_ip
from host.server import LinkCastServer
from host.session import Session
from host.sessionlog import log_agent_started, log_agent_stopped


class Agent:
    def __init__(self, code_ttl: float = config.CODE_LIFETIME_SECONDS) -> None:
        self.code_ttl = code_ttl
        self._session: Session | None = None
        self._hub: FrameHub | None = None
        self._capture: CaptureThread | None = None
        self._server: LinkCastServer | None = None
        self._worker: threading.Thread | None = None
        self._started_at = 0.0
        self._ip = ""
        self._ip_found = False

    # --- control -----------------------------------------------------------

    def start(self) -> None:
        """Start a new run. Raises OSError if the port is busy (nothing runs)."""
        if self._server is not None:
            return
        session = Session(lifetime=self.code_ttl)
        hub = FrameHub()
        # Bind first: if the port is taken we fail before any thread exists.
        server = LinkCastServer((config.BIND_ADDRESS, config.PORT), session, hub)
        capture = CaptureThread(hub)
        capture.start()
        # Daemon so a crash in the UI can never leave a process behind;
        # stop() still joins it for a clean shutdown.
        worker = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.25},
            name="http",
            daemon=True,
        )
        worker.start()
        self._session, self._hub, self._capture = session, hub, capture
        self._server, self._worker = server, worker
        self._started_at = time.monotonic()
        self._ip, self._ip_found = find_lan_ip()
        log_agent_started(config.PORT, session.code, self.code_ttl)

    def stop(self) -> None:
        """Stop the run; safe to call twice. The port is free afterwards."""
        server = self._server
        if server is None:
            return
        self._server = None
        hub, capture, worker = self._hub, self._capture, self._worker
        hub.close()  # wake every waiting stream handler so it can exit
        capture.stop()
        server.shutdown()
        server.server_close()  # releases the port
        worker.join(5)
        capture.join(5)
        server.tracker.end_all()
        log_agent_stopped()
        self._session = None

    def wait(self, timeout: float) -> bool:
        """Block up to ``timeout`` s; True while the server thread is alive."""
        if self._worker is None:
            return False
        self._worker.join(timeout)
        return self._worker.is_alive()

    # --- read-only info for the UI ----------------------------------------

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def session(self) -> Session | None:
        return self._session

    @property
    def ip(self) -> str:
        return self._ip

    @property
    def ip_found(self) -> bool:
        return self._ip_found

    @property
    def url(self) -> str:
        return f"http://{self._ip}:{config.PORT}" if self.running else ""

    @property
    def code(self) -> str:
        # Full code, for display only (window / banner). Never log it.
        return self._session.code if self._session else ""

    def code_seconds_left(self) -> float:
        if not self.running:
            return 0.0
        return max(0.0, self.code_ttl - (time.monotonic() - self._started_at))

    def viewer_count(self) -> int:
        server = self._server
        return server.tracker.active_count() if server else 0
