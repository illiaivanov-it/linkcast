"""Attempt limiter and its use in exchange_code. Injected clocks, no sleeping."""

from host.limiter import AttemptLimiter
from host.session import Session, exchange_code


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now


def make(clock=None):
    clock = clock or FakeClock()
    return AttemptLimiter(5, 60, 60, clock=clock), clock


def test_four_failures_do_not_lock():
    limiter, _ = make()
    counts = [limiter.record_failure("1.1.1.1") for _ in range(4)]
    assert counts == [1, 2, 3, 4]  # the N in "wrong code (N/5)"
    assert limiter.retry_after("1.1.1.1") == 0


def test_fifth_failure_starts_lockout_and_counts_down():
    limiter, clock = make()
    results = [limiter.record_failure("1.1.1.1") for _ in range(5)]
    assert results == [1, 2, 3, 4, 5]
    assert results[-1] >= limiter.limit  # at the limit means lockout
    assert limiter.retry_after("1.1.1.1") == 60
    clock.now += 10.5
    assert limiter.retry_after("1.1.1.1") == 50  # ceil(49.5)
    clock.now += 49.5
    assert limiter.retry_after("1.1.1.1") == 0


def test_after_lockout_a_fresh_count_starts():
    limiter, clock = make()
    for _ in range(5):
        limiter.record_failure("1.1.1.1")
    clock.now += 61
    counts = [limiter.record_failure("1.1.1.1") for _ in range(4)]
    assert counts == [1, 2, 3, 4]


def test_success_forgets_failures():
    limiter, _ = make()
    for _ in range(4):
        limiter.record_failure("1.1.1.1")
    limiter.record_success("1.1.1.1")
    counts = [limiter.record_failure("1.1.1.1") for _ in range(4)]
    assert counts == [1, 2, 3, 4]


def test_failures_outside_window_do_not_count():
    limiter, clock = make()
    for _ in range(4):
        limiter.record_failure("1.1.1.1")
    clock.now += 61
    assert limiter.record_failure("1.1.1.1") == 1


def test_ips_are_independent():
    limiter, _ = make()
    for _ in range(5):
        limiter.record_failure("1.1.1.1")
    assert limiter.retry_after("1.1.1.1") > 0
    assert limiter.retry_after("2.2.2.2") == 0
    assert limiter.record_failure("2.2.2.2") == 1


def test_stale_entries_are_pruned():
    limiter, clock = make()
    for n in range(100):
        limiter.record_failure(f"10.0.0.{n}")
    clock.now += 120
    limiter.record_failure("9.9.9.9")
    assert len(limiter._failures) < 5


# --- exchange_code with the limiter ----------------------------------------


def setup_exchange():
    limiter, clock = make()
    return Session(code="123456"), limiter, clock


def test_wrong_codes_lock_out_and_even_correct_code_gets_429():
    session, limiter, _ = setup_exchange()
    for _ in range(5):
        assert exchange_code(session, "code=000000", "1.1.1.1", limiter)[0] == 403
    status, message = exchange_code(session, "code=123456", "1.1.1.1", limiter)
    assert status == 429
    assert "60 seconds" in message
    assert not session._tokens


def test_other_ip_not_affected_by_lockout():
    session, limiter, _ = setup_exchange()
    for _ in range(5):
        exchange_code(session, "code=000000", "1.1.1.1", limiter)
    assert exchange_code(session, "code=123456", "2.2.2.2", limiter)[0] == 200


def test_correct_code_works_again_after_lockout():
    session, limiter, clock = setup_exchange()
    for _ in range(5):
        exchange_code(session, "code=000000", "1.1.1.1", limiter)
    clock.now += 61
    assert exchange_code(session, "code=123456", "1.1.1.1", limiter)[0] == 200


def test_only_wrong_codes_count():
    session, limiter, _ = setup_exchange()
    for _ in range(10):
        assert exchange_code(session, "", "1.1.1.1", limiter)[0] == 403  # missing
    assert limiter.retry_after("1.1.1.1") == 0
    for _ in range(4):
        exchange_code(session, "code=000000", "1.1.1.1", limiter)
    assert exchange_code(session, "code=123456", "1.1.1.1", limiter)[0] == 200
    # success reset the count: four more wrong codes still do not lock
    for _ in range(4):
        exchange_code(session, "code=000000", "1.1.1.1", limiter)
    assert limiter.retry_after("1.1.1.1") == 0


def test_expired_code_does_not_count():
    clock = FakeClock()
    session = Session(code="123456", lifetime=10, clock=clock)
    limiter = AttemptLimiter(5, 60, 60, clock=clock)
    clock.now += 11
    for _ in range(10):
        assert exchange_code(session, "code=123456", "1.1.1.1", limiter)[0] == 403
    assert limiter.retry_after("1.1.1.1") == 0
