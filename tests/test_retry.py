import pytest

from vidgen.retry import backoff_delays, call_with_retry


class Transient(Exception):
    pass


class Permanent(Exception):
    pass


def is_transient(e):
    return isinstance(e, Transient)


def scripted(outcomes):
    """A fake fn that raises or returns each outcome in turn, and counts its calls."""
    calls = []

    def fn():
        calls.append(None)
        out = outcomes[len(calls) - 1]
        if isinstance(out, BaseException):
            raise out
        return out

    return fn, calls


@pytest.mark.parametrize("attempts, base, expected", [
    (5, 1.0, [1, 2, 4, 8]),
    (1, 1.0, []),
    (6, 1.0, [1, 2, 4, 8, 10]),
    (3, 20.0, [20, 20]),
    (3, 0.0, [0, 0]),
])
def test_backoff_delays(attempts, base, expected):
    assert list(backoff_delays(attempts, base)) == expected


def test_huge_attempt_count_still_calls_and_caps_the_delay():
    fn, calls = scripted([Transient("x")] * 1100 + ["ok"])
    sleeps = []
    assert call_with_retry(fn, attempts=10 ** 12, base_delay=1.0, is_transient=is_transient, sleep=sleeps.append) == "ok"
    assert len(calls) == 1101
    assert sleeps[-1] == 10.0


def test_first_try_success_never_sleeps():
    fn, calls = scripted(["ok"])
    sleeps, retries = [], []
    result = call_with_retry(fn, attempts=5, base_delay=1.0, is_transient=is_transient,
                             sleep=sleeps.append, on_retry=lambda *a: retries.append(a))
    assert result == "ok"
    assert len(calls) == 1
    assert sleeps == []
    assert retries == []


def test_transient_failures_then_success():
    e1, e2 = Transient("one"), Transient("two")
    fn, calls = scripted([e1, e2, "ok"])
    sleeps, retries = [], []
    result = call_with_retry(fn, attempts=5, base_delay=1.0, is_transient=is_transient,
                             sleep=sleeps.append, on_retry=lambda *a: retries.append(a))
    assert result == "ok"
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]
    assert retries == [(1, e1, 1.0), (2, e2, 2.0)]


def test_exhausted_reraises_last_error_without_final_sleep():
    errors = [Transient("a"), Transient("b"), Transient("c")]
    fn, calls = scripted(errors)
    sleeps = []
    with pytest.raises(Transient) as info:
        call_with_retry(fn, attempts=3, base_delay=1.0, is_transient=is_transient, sleep=sleeps.append)
    assert info.value is errors[2]
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0]


def test_permanent_error_is_not_retried():
    fn, calls = scripted([Permanent("nope"), "never"])
    sleeps = []
    with pytest.raises(Permanent):
        call_with_retry(fn, attempts=5, base_delay=1.0, is_transient=is_transient, sleep=sleeps.append)
    assert len(calls) == 1
    assert sleeps == []


def test_single_attempt_does_not_retry_transient():
    fn, calls = scripted([Transient("x"), "never"])
    sleeps = []
    with pytest.raises(Transient):
        call_with_retry(fn, attempts=1, base_delay=1.0, is_transient=is_transient, sleep=sleeps.append)
    assert len(calls) == 1
    assert sleeps == []


def test_keyboard_interrupt_is_never_retried():
    fn, calls = scripted([KeyboardInterrupt(), "never"])
    sleeps = []
    with pytest.raises(KeyboardInterrupt):
        call_with_retry(fn, attempts=5, base_delay=1.0, is_transient=lambda e: True, sleep=sleeps.append)
    assert len(calls) == 1
    assert sleeps == []


@pytest.mark.parametrize("attempts, base", [(0, 1.0), (1, -1.0)])
def test_invalid_arguments(attempts, base):
    with pytest.raises(ValueError):
        call_with_retry(lambda: "x", attempts=attempts, base_delay=base,
                        is_transient=is_transient, sleep=lambda s: None)
