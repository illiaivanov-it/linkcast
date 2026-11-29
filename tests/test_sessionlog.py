"""Session tracking and the event log file. Injected clocks, temp dirs only."""

import logging
import re
from datetime import datetime
from pathlib import Path

import pytest

from host import sessionlog
from host.limiter import AttemptLimiter
from host.session import Session, audit, exchange_code
from host.sessionlog import (
    SessionRecord,
    SessionTracker,
    format_duration,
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
    started = []
    tracker = SessionTracker(
        grace,
        clock=clock,
        on_end=ended.append,
        on_start=lambda token, ip: started.append((token, ip)),
    )
    return tracker, clock, ended, started


def test_reconnect_within_grace_is_one_session():
    tracker, clock, ended, _ = make_tracker()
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
    tracker, clock, ended, _ = make_tracker()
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
    tracker, clock, ended, _ = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 10
    tracker.stream_closed(TOKEN)
    closed_at = clock.now
    clock.now += 500
    tracker.sweep()
    assert ended[0].end == closed_at


def test_active_count_counts_tokens_not_streams():
    tracker, _, _, _ = make_tracker()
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
    tracker, clock, ended, _ = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 10_000
    tracker.sweep()
    assert ended == []


def test_end_all_ends_open_sessions_now():
    tracker, clock, ended, _ = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    clock.now += 42
    tracker.end_all()
    assert len(ended) == 1
    assert ended[0].end == clock.now
    assert tracker.active_count() == 0
    tracker.end_all()
    assert len(ended) == 1


def test_record_has_only_redacted_token():
    tracker, _, ended, _ = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    tracker.end_all()
    assert ended[0].token == "Kv***"
    assert TOKEN not in format_session(ended[0])


def test_session_line_format():
    line = format_session(
        SessionRecord(token="Kv***", ip="192.168.0.5", start=0.0, end=2832.0)
    )
    assert line == "192.168.0.5 ended, 47m 12s  token=Kv***"


def test_duration_format():
    assert format_duration(0) == "0s"
    assert format_duration(4) == "4s"
    assert format_duration(48 * 60 + 13) == "48m 13s"
    assert format_duration(60) == "1m 00s"
    assert format_duration(3600 + 2 * 60 + 13) == "1h 02m 13s"
    assert format_duration(3600) == "1h 00m 00s"
    assert format_duration(4.9) == "4s"


def test_connected_logged_once_across_reconnect_within_grace():
    tracker, clock, ended, started = make_tracker()
    tracker.stream_opened(TOKEN, "10.0.0.5")
    tracker.stream_opened(TOKEN, "10.0.0.5")  # second stream of the same display
    tracker.stream_closed(TOKEN)
    tracker.stream_closed(TOKEN)
    clock.now += 30
    tracker.sweep()
    tracker.stream_opened(TOKEN, "10.0.0.5")  # reconnect inside the grace period
    assert started == [("Kv***", "10.0.0.5")]
    tracker.stream_closed(TOKEN)
    clock.now += 61
    tracker.sweep()
    tracker.stream_opened(TOKEN, "10.0.0.5")  # after the session ended: new one
    assert len(started) == 2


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
    sessionlog.log_agent_started("10.0.0.1", 8080, "123456")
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
    assert "REJECT   10.0.0.9 wrong code" in text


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


# --- column layout -----------------------------------------------------------

LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)  (.{7})  (.*)$")


def test_every_event_has_the_column_layout(monkeypatch, tmp_path, clean_audit):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = setup_file_log()
    clock = FakeClock()
    session = Session(code="123456", lifetime=10, clock=clock)
    limiter = AttemptLimiter(5, 60, 60, clock=clock)
    tracker = SessionTracker(60, clock=clock)

    sessionlog.log_agent_started("10.11.9.50", 8080, "439201")
    tracker.stream_opened(TOKEN, "10.11.5.151")
    for _ in range(5):
        exchange_code(session, "code=000000", "10.11.8.99", limiter)
    clock.now += 11
    exchange_code(session, "code=123456", "10.11.5.151")  # correct but expired
    clock.now += 2832
    tracker.end_all()
    sessionlog.log_agent_stopped()
    for handler in audit.handlers:
        handler.flush()

    lines = path.read_text(encoding="utf-8").splitlines()
    parsed = [LINE.match(line) for line in lines]
    assert all(parsed), lines
    for m in parsed:
        datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
    assert [(m.group(2), m.group(3)) for m in parsed] == [
        ("START  ", "agent on 10.11.9.50:8080  code=43***"),
        ("SESSION", "10.11.5.151 connected  token=Kv***"),
        ("REJECT ", "10.11.8.99 wrong code (1/5)"),
        ("REJECT ", "10.11.8.99 wrong code (2/5)"),
        ("REJECT ", "10.11.8.99 wrong code (3/5)"),
        ("REJECT ", "10.11.8.99 wrong code (4/5)"),
        ("REJECT ", "10.11.8.99 wrong code (5/5)"),
        ("LOCKOUT", "10.11.8.99 for 60s"),
        ("REJECT ", "10.11.5.151 expired code"),
        ("SESSION", "10.11.5.151 ended, 47m 23s  token=Kv***"),
        ("STOP   ", "agent stopped"),
    ]
    assert lines[0][19:] == "  START    agent on 10.11.9.50:8080  code=43***"


def test_unknown_token_line(monkeypatch, tmp_path, clean_audit):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = setup_file_log()
    from host.session import log_event

    log_event("REJECT", "10.0.0.7 unknown token  token=Kv8sQ2xYz***")
    for handler in audit.handlers:
        handler.flush()
    line = path.read_text(encoding="utf-8").splitlines()[0]
    assert line[19:] == "  REJECT   10.0.0.7 unknown token  token=Kv***"
