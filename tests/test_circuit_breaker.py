import pytest
from unittest.mock import patch
from agents.circuit_breaker import CircuitBreaker, CircuitBreakerRegistry

@pytest.mark.unit
def test_initial_state_is_closed():
    cb = CircuitBreaker()
    assert cb.state == 'closed'
    assert cb.should_allow() is True

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_stays_closed_below_threshold(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == 'closed'
    assert cb.should_allow() is True

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_trips_to_open_after_threshold(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=3, window_seconds=300)
    cb.record_failure()
    cb.record_failure()
    cb.record_failure()
    assert cb.state == 'open'

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_open_blocks_remediation(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=2)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == 'open'
    assert cb.should_allow() is False

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_open_to_half_open_after_timeout(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=120)
    cb.record_failure()
    assert cb.state == 'open'
    
    mock_time.return_value = 1120.0
    assert cb.state == 'half_open'

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_half_open_allows_one_attempt(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=120)
    cb.record_failure()
    
    mock_time.return_value = 1120.0
    assert cb.state == 'half_open'
    assert cb.should_allow() is True

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_half_open_success_resets_to_closed(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=120)
    cb.record_failure()
    
    mock_time.return_value = 1120.0
    cb.record_success()
    assert cb.state == 'closed'

@pytest.mark.unit
@patch('agents.circuit_breaker.time.time')
def test_half_open_failure_reopens(mock_time):
    mock_time.return_value = 1000.0
    cb = CircuitBreaker(failure_threshold=1, recovery_timeout=120)
    cb.record_failure()
    
    mock_time.return_value = 1120.0
    cb.record_failure()
    assert cb.state == 'open'
