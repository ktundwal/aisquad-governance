"""Circuit breaker pattern for AI agent resilience."""

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Any


class CircuitState(Enum):
    """Circuit breaker states."""

    CLOSED = "closed"  # Normal operation, requests flow through
    OPEN = "open"  # Failures exceeded threshold, requests blocked
    HALF_OPEN = "half_open"  # Testing if service recovered


class CircuitBreakerOpenException(Exception):
    """Raised when circuit breaker is open."""

    def __init__(self, name: str, failures: int, recovery_at: float):
        self.name = name
        self.failures = failures
        self.recovery_at = recovery_at
        wait_seconds = max(0, recovery_at - time.monotonic())
        super().__init__(
            f"Circuit breaker '{name}' is open after {failures} failures. "
            f"Retry in {wait_seconds:.1f}s"
        )


@dataclass
class CircuitStats:
    """Statistics for a circuit."""

    name: str
    state: CircuitState
    failure_count: int
    success_count: int
    last_failure_time: float | None
    last_success_time: float | None
    total_calls: int
    total_failures: int


@dataclass
class CircuitConfig:
    """Configuration for a circuit.

    Attributes:
        failure_threshold: Failures before opening circuit
        recovery_timeout: Seconds before trying half-open
        half_open_max_calls: Max calls in half-open state
        success_threshold: Successes in half-open to close circuit
    """

    failure_threshold: int = 5
    recovery_timeout: float = 60.0
    half_open_max_calls: int = 1
    success_threshold: int = 1


@dataclass
class Circuit:
    """Internal circuit state."""

    name: str
    config: CircuitConfig
    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    success_count: int = 0
    half_open_calls: int = 0
    last_failure_time: float | None = None
    last_success_time: float | None = None
    opened_at: float | None = None
    total_calls: int = 0
    total_failures: int = 0


class CircuitBreaker:
    """Circuit breaker for handling cascading failures.

    Implements the circuit breaker pattern:
    - CLOSED: Normal operation, track failures
    - OPEN: After threshold failures, reject all calls for recovery_timeout
    - HALF_OPEN: After timeout, allow limited calls to test recovery

    Example:
        breaker = CircuitBreaker(
            failure_threshold=3,
            recovery_timeout=60.0
        )

        async def call_api():
            async with breaker.protect("external_api"):
                return await risky_api_call()

        # Or check manually
        if breaker.can_call("external_api"):
            try:
                result = await api_call()
                breaker.record_success("external_api")
            except Exception:
                breaker.record_failure("external_api")
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        half_open_max_calls: int = 1,
        success_threshold: int = 1,
        on_state_change: Any | None = None,
    ):
        """Initialize circuit breaker.

        Args:
            failure_threshold: Failures before opening circuit
            recovery_timeout: Seconds before trying half-open
            half_open_max_calls: Max calls allowed in half-open state
            success_threshold: Successes needed in half-open to close
            on_state_change: Callback(name, old_state, new_state)
        """
        self.default_config = CircuitConfig(
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout,
            half_open_max_calls=half_open_max_calls,
            success_threshold=success_threshold,
        )
        self.on_state_change = on_state_change
        self._circuits: dict[str, Circuit] = {}
        self._lock = asyncio.Lock()

    def _get_circuit(self, name: str) -> Circuit:
        """Get or create circuit by name."""
        if name not in self._circuits:
            self._circuits[name] = Circuit(name=name, config=self.default_config)
        return self._circuits[name]

    def _transition_state(self, circuit: Circuit, new_state: CircuitState) -> None:
        """Transition circuit to new state."""
        if circuit.state == new_state:
            return

        old_state = circuit.state
        circuit.state = new_state

        if new_state == CircuitState.OPEN:
            circuit.opened_at = time.monotonic()
            circuit.half_open_calls = 0
        elif new_state == CircuitState.HALF_OPEN:
            circuit.half_open_calls = 0
            circuit.success_count = 0
        elif new_state == CircuitState.CLOSED:
            circuit.failure_count = 0
            circuit.success_count = 0
            circuit.opened_at = None

        if self.on_state_change:
            try:
                self.on_state_change(circuit.name, old_state, new_state)
            except Exception:
                pass  # Don't let callback failures affect circuit

    def _check_recovery(self, circuit: Circuit) -> None:
        """Check if open circuit should transition to half-open."""
        if circuit.state != CircuitState.OPEN:
            return

        if circuit.opened_at is None:
            return

        elapsed = time.monotonic() - circuit.opened_at
        if elapsed >= circuit.config.recovery_timeout:
            self._transition_state(circuit, CircuitState.HALF_OPEN)

    def can_call(self, name: str) -> bool:
        """Check if a call can be made through the circuit.

        Args:
            name: Circuit name

        Returns:
            True if call is allowed
        """
        circuit = self._get_circuit(name)
        self._check_recovery(circuit)

        if circuit.state == CircuitState.CLOSED:
            return True
        elif circuit.state == CircuitState.OPEN:
            return False
        else:  # HALF_OPEN
            return circuit.half_open_calls < circuit.config.half_open_max_calls

    def record_success(self, name: str) -> None:
        """Record a successful call.

        Args:
            name: Circuit name
        """
        circuit = self._get_circuit(name)
        circuit.total_calls += 1
        circuit.last_success_time = time.monotonic()

        if circuit.state == CircuitState.HALF_OPEN:
            circuit.success_count += 1
            if circuit.success_count >= circuit.config.success_threshold:
                self._transition_state(circuit, CircuitState.CLOSED)
        elif circuit.state == CircuitState.CLOSED:
            # Reset failure count on success
            circuit.failure_count = 0

    def record_failure(self, name: str) -> None:
        """Record a failed call.

        Args:
            name: Circuit name
        """
        circuit = self._get_circuit(name)
        circuit.total_calls += 1
        circuit.total_failures += 1
        circuit.last_failure_time = time.monotonic()

        if circuit.state == CircuitState.HALF_OPEN:
            # Any failure in half-open reopens circuit
            self._transition_state(circuit, CircuitState.OPEN)
        elif circuit.state == CircuitState.CLOSED:
            circuit.failure_count += 1
            if circuit.failure_count >= circuit.config.failure_threshold:
                self._transition_state(circuit, CircuitState.OPEN)

    @asynccontextmanager
    async def protect(self, name: str):
        """Context manager for protected calls.

        Args:
            name: Circuit name

        Raises:
            CircuitBreakerOpenException: If circuit is open

        Yields:
            None (execute your code in the context)
        """
        circuit = self._get_circuit(name)
        self._check_recovery(circuit)

        if circuit.state == CircuitState.OPEN:
            recovery_at = (circuit.opened_at or 0) + circuit.config.recovery_timeout
            raise CircuitBreakerOpenException(name, circuit.failure_count, recovery_at)

        if circuit.state == CircuitState.HALF_OPEN:
            if circuit.half_open_calls >= circuit.config.half_open_max_calls:
                recovery_at = (circuit.opened_at or 0) + circuit.config.recovery_timeout
                raise CircuitBreakerOpenException(name, circuit.failure_count, recovery_at)
            circuit.half_open_calls += 1

        try:
            yield
            self.record_success(name)
        except Exception:
            self.record_failure(name)
            raise

    def get_state(self, name: str) -> CircuitState:
        """Get current state of a circuit.

        Args:
            name: Circuit name

        Returns:
            Current circuit state
        """
        circuit = self._get_circuit(name)
        self._check_recovery(circuit)
        return circuit.state

    def get_stats(self, name: str) -> CircuitStats:
        """Get statistics for a circuit.

        Args:
            name: Circuit name

        Returns:
            CircuitStats with current state and counts
        """
        circuit = self._get_circuit(name)
        self._check_recovery(circuit)

        return CircuitStats(
            name=circuit.name,
            state=circuit.state,
            failure_count=circuit.failure_count,
            success_count=circuit.success_count,
            last_failure_time=circuit.last_failure_time,
            last_success_time=circuit.last_success_time,
            total_calls=circuit.total_calls,
            total_failures=circuit.total_failures,
        )

    def get_all_stats(self) -> dict[str, CircuitStats]:
        """Get statistics for all circuits."""
        return {name: self.get_stats(name) for name in self._circuits}

    def reset(self, name: str | None = None) -> None:
        """Reset circuit(s) to closed state.

        Args:
            name: Specific circuit to reset, or None for all
        """
        if name:
            if name in self._circuits:
                circuit = self._circuits[name]
                self._transition_state(circuit, CircuitState.CLOSED)
                circuit.total_calls = 0
                circuit.total_failures = 0
        else:
            for circuit in self._circuits.values():
                self._transition_state(circuit, CircuitState.CLOSED)
                circuit.total_calls = 0
                circuit.total_failures = 0

    def force_open(self, name: str) -> None:
        """Force a circuit to open state (for testing/maintenance).

        Args:
            name: Circuit name
        """
        circuit = self._get_circuit(name)
        self._transition_state(circuit, CircuitState.OPEN)
