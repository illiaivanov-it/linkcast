"""Event log file and per-display session tracking.

Only events go to the file (start/stop, rejections, lockouts, session start
and end). Per-request access lines stay on the console, so a flood of
requests cannot push useful history out of the rotating file. Every line is
scrubbed, so a full code or token can never reach the file.
"""

import logging
import logging.handlers
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from host import config
from host.session import audit, log_event, redact_code, scrub_log_text

LOG_FILE_NAME = "linkcast.log"
_HANDLER_NAME = "linkcast-file-log"


class _ScrubFilter(logging.Filter):
    """Last line of defence: redact code=/token= values in the final message."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = scrub_log_text(record.getMessage())
        record.args = None
        return True


# On the logger itself so the console copy is scrubbed too.
audit.addFilter(_ScrubFilter())
audit.setLevel(logging.INFO)


def log_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "LinkCast" / "logs"


def setup_file_log(directory: Path | None = None) -> Path | None:
    """Attach the rotating file handler. None (agent keeps running) on failure."""
    directory = directory or log_dir()
    path = directory / LOG_FILE_NAME
    close_file_log()  # never stack two handlers on repeated calls
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            path,
            maxBytes=config.LOG_MAX_BYTES,
            backupCount=config.LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError as exc:
        logging.getLogger("linkcast").warning("Cannot write log file %s: %s", path, exc)
        return None
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(
        logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    handler.addFilter(_ScrubFilter())
    # Propagation stays on: the console (root handler) shows the same events.
    audit.addHandler(handler)
    return path


def close_file_log() -> None:
    for handler in list(audit.handlers):
        if handler.get_name() == _HANDLER_NAME:
            audit.removeHandler(handler)
            handler.close()


def log_agent_started(ip: str, port: int, code: str) -> None:
    log_event("START", f"agent on {ip}:{port}  code={redact_code(code)}***")


def log_agent_stopped() -> None:
    log_event("STOP", "agent stopped")


@dataclass(frozen=True)
class SessionRecord:
    token: str  # already redacted, e.g. "Kv***"
    ip: str
    start: float  # epoch seconds
    end: float


def format_duration(seconds: float) -> str:
    """4s, 48m 13s, 1h 02m 13s (minutes padded only when hours are shown)."""
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_session(record: SessionRecord) -> str:
    duration = format_duration(record.end - record.start)
    return f"{record.ip} ended, {duration}  token={record.token}"


def log_session_end(record: SessionRecord) -> None:
    log_event("SESSION", format_session(record))


def log_session_start(token: str, ip: str) -> None:
    # ``token`` is already redacted, like in SessionRecord.
    log_event("SESSION", f"{ip} connected  token={token}")


class _Entry:
    def __init__(self, ip: str, start: float) -> None:
        self.ip = ip
        self.start = start
        self.open_streams = 0
        self.last_close = start


class SessionTracker:
    """One session = one token = one display, from first stream to last close."""

    def __init__(
        self,
        grace_seconds: float,
        clock: Callable[[], float] = time.time,
        on_end: Callable[[SessionRecord], None] = log_session_end,
        on_start: Callable[[str, str], None] = log_session_start,
    ) -> None:
        self._grace = grace_seconds
        self._clock = clock
        self._on_end = on_end
        self._on_start = on_start
        self._lock = threading.Lock()
        self._entries: dict[str, _Entry] = {}

    def stream_opened(self, token: str, ip: str) -> None:
        with self._lock:
            entry = self._entries.get(token)
            is_new = entry is None
            if entry is None:
                entry = self._entries[token] = _Entry(ip, self._clock())
            entry.open_streams += 1
        if is_new:  # reconnects within the grace period are not a new session
            self._on_start(redact_code(token) + "***", ip)

    def stream_closed(self, token: str) -> None:
        with self._lock:
            entry = self._entries.get(token)
            if entry is None or entry.open_streams == 0:
                return
            entry.open_streams -= 1
            if entry.open_streams == 0:
                entry.last_close = self._clock()

    def sweep(self) -> None:
        """End sessions that have had no open stream for the grace period."""
        with self._lock:
            now = self._clock()
            done = [
                self._finish(token, entry.last_close)
                for token, entry in list(self._entries.items())
                if entry.open_streams == 0 and now - entry.last_close >= self._grace
            ]
        for record in done:
            self._on_end(record)

    def end_all(self) -> None:
        """Agent is stopping: end everything; open sessions end now."""
        with self._lock:
            now = self._clock()
            done = [
                self._finish(token, now if entry.open_streams else entry.last_close)
                for token, entry in list(self._entries.items())
            ]
        for record in done:
            self._on_end(record)

    def active_count(self) -> int:
        """Displays watching right now (tokens with at least one open stream)."""
        with self._lock:
            return sum(1 for e in self._entries.values() if e.open_streams > 0)

    def _finish(self, token: str, end: float) -> SessionRecord:
        # Caller holds the lock. The record carries only the redacted token.
        entry = self._entries.pop(token)
        return SessionRecord(
            token=redact_code(token) + "***", ip=entry.ip, start=entry.start, end=end
        )
