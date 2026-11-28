"""Session tracking and the event log file. Injected clocks, temp dirs only."""

import logging
from pathlib import Path

import pytest

from host import sessionlog
from host.session import Session, audit, exchange_code
from host.sessionlog import (
    SessionRecord,
    SessionTracker,
    format_session,
    log_dir,
    setup_file_log,
)

TOKEN = "Kv8sQ2xYzAbCdEfGhIjKlM"


class FakeClock:
    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now


def make_tracker(grace=60):
    clock = FakeClock()
    ended = []
    return SessionTracker(grace, clock=clock, on_end=ended.append), clock, ended


def test_reconnect_within_grace_is_one_session():
    tracker, clock, ended = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 100
    tracker.stream_closed(TOKEN)
    clock.now += 30
    tracker.sweep()
    assert ended == []
    tracker.stream_opened(TOKEN, "10.0.0.6")
    clock.now += 50
    tracker.stream_closed(TOKEN)
    clock.now += 60
    tracker.sweep()
    assert len(ended) == 1
    assert ended[0].ip == "10.0.0.5"  # first ip seen
    assert ended[0].end - ended[0].start == 180


def test_separate_sessions_after_grace():
    tracker, clock, ended = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    tracker.stream_closed(TOKEN)
    clock.now += 61
    tracker.sweep()
    assert len(ended) == 1
    tracker.stream_opened(TOKEN, "10.0.0.5")
    tracker.stream_closed(TOKEN)
    clock.now += 61
    tracker.sweep()
    assert len(ended) == 2


def test_end_time_is_last_close_not_sweep_time():
    tracker, clock, ended = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 10
    tracker.stream_closed(TOKEN)
    closed_at = clock.now
    clock.now += 500
    tracker.sweep()
    assert ended[0].end == closed_at


def test_active_count_counts_tokens_not_streams():
    tracker, _, _ = make_tracker()
    tracker.stream_opened("tokenA-xxxx", "10.0.0.5")
    tracker.stream_opened("tokenA-xxxx", "10.0.0.5")
    assert tracker.active_count() == 1
    tracker.stream_opened("tokenB-xxxx", "10.0.0.6")
    assert tracker.active_count() == 2
    tracker.stream_closed("tokenA-xxxx")
    assert tracker.active_count() == 2  # one stream of A still open
    tracker.stream_closed("tokenA-xxxx")
    assert tracker.active_count() == 1


def test_open_session_is_not_swept():
    tracker, clock, ended = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 10_000
    tracker.sweep()
    assert ended == []


def test_end_all_ends_open_sessions_now():
    tracker, clock, ended = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 42
    tracker.end_all()
    assert len(ended) == 1
    assert ended[0].end == clock.now
    assert tracker.active_count() == 0
    tracker.end_all()
    assert len(ended) == 1


def test_record_has_only_redacted_token():
    tracker, _, ended = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    tracker.end_all()
    assert ended[0].token == "Kv***"
    assert TOKEN not in format_session(ended[0])


def test_session_line_format():
    line = format_session(
        SessionRecord(token="Kv***", ip="192.168.0.5", start=0.0, end=2832.0)
    )
    assert line.startswith("session token=Kv*** ip=192.168.0.5 start=")
    assert line.endswith("duration=0:47:12")


# --- log file ----------------------------------------------------------------


@pytest.fixture
def clean_audit():
    yield
    sessionlog.close_file_log()


def test_log_dir_respects_localappdata(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert log_dir() == tmp_path / "LinkCast" / "logs"


def test_log_dir_fallback_without_localappdata(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert log_dir() == Path.home() / "AppData" / "Local" / "LinkCast" / "logs"


def test_file_log_never_holds_full_code_or_token(monkeypatch, tmp_path, clean_audit):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = setup_file_log()
    assert path == tmp_path / "LinkCast" / "logs" / "linkcast.log"
    audit.info("oops token=%s code=%s", TOKEN, "123456")
    audit.info("oops token=%s", TOKEN)
    sessionlog.log_agent_started(8080, "123456", 3600)
    session = Session(code="123456")
    exchange_code(session, "code=999999", "10.0.0.9")
    for handler in audit.handlers:
        handler.flush()
    text = path.read_text(encoding="utf-8")
    assert TOKEN not in text
    assert "123456" not in text
    assert "999999" not in text
    assert "token=Kv***" in text
    assert "code=12***" in text
    assert "rejected wrong code ip=10.0.0.9" in text


def test_setup_twice_does_not_stack_handlers(tmp_path, clean_audit):
    setup_file_log(tmp_path)
    setup_file_log(tmp_path)
    handlers = [
        h for h in audit.handlers if isinstance(h, logging.handlers.RotatingFileHandler)
    ]
    assert len(handlers) == 1


def test_unwritable_log_dir_returns_none(tmp_path, clean_audit):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert setup_file_log(blocker / "sub") is None
