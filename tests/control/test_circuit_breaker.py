from src.control.circuit_breaker import CircuitBreaker, CircuitState


def test_circuit_opens_after_threshold() -> None:
    cb = CircuitBreaker(failure_threshold=3, recovery_seconds=60)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
    cb.record_failure()
    assert cb.state == CircuitState.OPEN


def test_circuit_closed_allows_entry() -> None:
    cb = CircuitBreaker(failure_threshold=3)
    assert cb.allows_entry() is True


def test_circuit_open_blocks_entry() -> None:
    cb = CircuitBreaker(failure_threshold=1)
    cb.record_failure()
    assert cb.allows_entry() is False


def test_success_resets_failure_count() -> None:
    cb = CircuitBreaker(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    cb.record_success()
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CircuitState.CLOSED
