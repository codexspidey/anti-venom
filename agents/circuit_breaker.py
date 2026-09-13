import time
import threading
import logging
from typing import Dict, List, Optional
from enum import Enum

logger = logging.getLogger(__name__)

class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"

class CircuitBreaker:
    def __init__(self, failure_threshold: int = 3, window_seconds: float = 300.0, recovery_timeout: float = 120.0):
        self.failure_threshold = failure_threshold
        self.window_seconds = window_seconds
        self.recovery_timeout = recovery_timeout
        
        self._state = CircuitState.CLOSED
        self._failures: List[float] = []
        self._last_opened_time: Optional[float] = None
        self._lock = threading.Lock()

    def _update_state(self) -> None:
        """Check if OPEN state should transition to HALF_OPEN."""
        now = time.time()
        if self._state == CircuitState.OPEN:
            if self._last_opened_time and (now - self._last_opened_time) >= self.recovery_timeout:
                self._state = CircuitState.HALF_OPEN
                logger.info("Circuit breaker transitioned to HALF_OPEN")

    def should_allow(self) -> bool:
        with self._lock:
            self._update_state()
            return self._state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)

    def record_success(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failures.clear()
            self._last_opened_time = None
            logger.info("Circuit breaker recorded success, transitioned to CLOSED")

    def record_failure(self) -> None:
        with self._lock:
            now = time.time()
            self._update_state()
            
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._last_opened_time = now
                logger.info("Circuit breaker recorded failure in HALF_OPEN, transitioned to OPEN")
                return

            if self._state == CircuitState.CLOSED:
                self._failures.append(now)
                # Cleanup old failures outside window
                self._failures = [f for f in self._failures if now - f <= self.window_seconds]
                
                if len(self._failures) >= self.failure_threshold:
                    self._state = CircuitState.OPEN
                    self._last_opened_time = now
                    logger.warning("Circuit breaker threshold reached, transitioned to OPEN")

    @property
    def state(self) -> str:
        with self._lock:
            self._update_state()
            return self._state.value


class CircuitBreakerRegistry:
    def __init__(self, **kwargs):
        self._breakers: Dict[str, CircuitBreaker] = {}
        self._lock = threading.Lock()
        self._kwargs = kwargs

    def get(self, group_name: str) -> CircuitBreaker:
        with self._lock:
            if group_name not in self._breakers:
                self._breakers[group_name] = CircuitBreaker(**self._kwargs)
            return self._breakers[group_name]

    def get_all_states(self) -> Dict[str, str]:
        with self._lock:
            return {name: breaker.state for name, breaker in self._breakers.items()}
