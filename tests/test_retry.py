import pytest

from snopout.connectors.errors import ConnectorError
from snopout.pipeline.retry import backoff_ceiling, with_retry


def flaky(failures: int, status: int = 503, retryable: bool = True):
    # Returns a function that raises `failures` times, then returns 'ok'.
    state = {"calls": 0}

    def func():
        state["calls"] += 1
        if state["calls"] <= failures:
            raise ConnectorError(f"HTTP {status}", status, retryable=retryable)
        return "ok"

    func.state = state
    return func


def test_transient_errors_are_retried_until_success():
    func, waits = flaky(failures=2), []
    assert with_retry(func, sleep=waits.append) == "ok"  # fake sleep: records the wait, does not wait
    assert func.state["calls"] == 3
    assert len(waits) == 2


def test_permanent_error_is_raised_immediately():
    func, waits = flaky(failures=5, status=401, retryable=False), []
    with pytest.raises(ConnectorError):
        with_retry(func, sleep=waits.append)
    assert func.state["calls"] == 1
    assert waits == []


def test_gives_up_after_max_attempts():
    func = flaky(failures=99)
    with pytest.raises(ConnectorError):
        with_retry(func, max_attempts=4, sleep=lambda s: None)
    assert func.state["calls"] == 4


@pytest.mark.parametrize("attempt, expected", [(1, 1.0), (2, 2.0), (3, 4.0), (6, 30.0)])
def test_backoff_ceiling_doubles_and_is_capped(attempt, expected):
    assert backoff_ceiling(attempt) == expected


def test_each_wait_stays_below_its_ceiling():
    func, waits = flaky(failures=3), []
    with_retry(func, max_attempts=4, sleep=waits.append)
    assert all(0 <= wait <= backoff_ceiling(i + 1) for i, wait in enumerate(waits))