import pytest

from lead_desk.retry import retry


def test_retry_backoff_then_success():
    waits = []
    calls = {"n": 0}

    def operation():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("cold")
        return "up"

    result = retry(
        operation,
        attempts=4,
        base_delay=1,
        sleeper=lambda delay: waits.append(delay),
        retry_on=(ConnectionError,),
        on_wait=lambda attempt, delay, exc: None,
    )
    assert result == "up"
    assert waits == [1, 2]


def test_retry_stops_on_unrelated_error():
    def operation():
        raise ValueError("sql")

    with pytest.raises(ValueError):
        retry(operation, attempts=3, sleeper=lambda _d: None, retry_on=(ConnectionError,))
