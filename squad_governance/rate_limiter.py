"""Rate limiting for AI agent API calls."""

import time
from collections import deque
from dataclasses import dataclass, field
from threading import Lock


class RateLimitExceededException(Exception):
    """Raised when rate limit is exceeded."""

    def __init__(self, agent_name: str, requests: int, limit: int, window_seconds: float):
        self.agent_name = agent_name
        self.requests = requests
        self.limit = limit
        self.window_seconds = window_seconds
        super().__init__(
            f"Rate limit exceeded for {agent_name}: {requests} requests in {window_seconds}s (limit: {limit})"
        )


@dataclass
class RateLimitConfig:
    """Rate limit configuration.

    Attributes:
        requests_per_minute: Max requests per minute (default 60)
        requests_per_hour: Max requests per hour (default 1000)
        tokens_per_minute: Max tokens per minute (default 100000)
        per_agent_overrides: Override limits for specific agents
    """

    requests_per_minute: int = 60
    requests_per_hour: int = 1000
    tokens_per_minute: int = 100_000
    per_agent_overrides: dict[str, dict[str, int]] = field(default_factory=dict)

    def get_limit(self, agent_name: str, limit_type: str) -> int:
        """Get limit for agent, with override support."""
        if agent_name in self.per_agent_overrides:
            override = self.per_agent_overrides[agent_name].get(limit_type)
            if override is not None:
                return override
        return getattr(self, limit_type)


class RateLimiter:
    """Rate limiter using sliding window algorithm.

    Tracks request counts and token usage per agent within
    configurable time windows.

    Example:
        limiter = RateLimiter(RateLimitConfig(requests_per_minute=30))

        # Check and record a request
        limiter.acquire("architect")  # Raises if over limit

        # Check without recording
        if limiter.can_acquire("architect"):
            limiter.acquire("architect")

        # Record token usage
        limiter.record_tokens("architect", 1500)
    """

    def __init__(self, config: RateLimitConfig | None = None):
        """Initialize rate limiter.

        Args:
            config: Rate limit configuration (uses defaults if None)
        """
        self.config = config or RateLimitConfig()
        self._lock = Lock()

        # Sliding window: agent -> deque of (timestamp, count)
        self._minute_windows: dict[str, deque[tuple[float, int]]] = {}
        self._hour_windows: dict[str, deque[tuple[float, int]]] = {}
        self._token_windows: dict[str, deque[tuple[float, int]]] = {}

    def _get_window_count(self, window: deque[tuple[float, int]], window_seconds: float) -> int:
        """Get count within the sliding window."""
        now = time.monotonic()
        cutoff = now - window_seconds

        # Remove expired entries
        while window and window[0][0] < cutoff:
            window.popleft()

        return sum(count for _, count in window)

    def _add_to_window(self, window: deque[tuple[float, int]], count: int = 1) -> None:
        """Add entry to sliding window."""
        window.append((time.monotonic(), count))

    def can_acquire(self, agent_name: str, count: int = 1) -> bool:
        """Check if a request can be made without exceeding limits.

        Args:
            agent_name: Name of the agent
            count: Number of requests (default 1)

        Returns:
            True if within limits, False otherwise
        """
        with self._lock:
            # Check minute limit
            minute_window = self._minute_windows.get(agent_name, deque())
            minute_count = self._get_window_count(minute_window, 60.0)
            minute_limit = self.config.get_limit(agent_name, "requests_per_minute")

            if minute_count + count > minute_limit:
                return False

            # Check hour limit
            hour_window = self._hour_windows.get(agent_name, deque())
            hour_count = self._get_window_count(hour_window, 3600.0)
            hour_limit = self.config.get_limit(agent_name, "requests_per_hour")

            if hour_count + count > hour_limit:
                return False

            return True

    def acquire(self, agent_name: str, count: int = 1) -> None:
        """Acquire permission for request(s).

        Args:
            agent_name: Name of the agent
            count: Number of requests (default 1)

        Raises:
            RateLimitExceededException: If limits exceeded
        """
        with self._lock:
            # Initialize windows if needed
            if agent_name not in self._minute_windows:
                self._minute_windows[agent_name] = deque()
            if agent_name not in self._hour_windows:
                self._hour_windows[agent_name] = deque()

            # Check and record minute
            minute_count = self._get_window_count(self._minute_windows[agent_name], 60.0)
            minute_limit = self.config.get_limit(agent_name, "requests_per_minute")

            if minute_count + count > minute_limit:
                raise RateLimitExceededException(
                    agent_name, minute_count + count, minute_limit, 60.0
                )

            # Check and record hour
            hour_count = self._get_window_count(self._hour_windows[agent_name], 3600.0)
            hour_limit = self.config.get_limit(agent_name, "requests_per_hour")

            if hour_count + count > hour_limit:
                raise RateLimitExceededException(agent_name, hour_count + count, hour_limit, 3600.0)

            # Record the request
            self._add_to_window(self._minute_windows[agent_name], count)
            self._add_to_window(self._hour_windows[agent_name], count)

    def can_use_tokens(self, agent_name: str, tokens: int) -> bool:
        """Check if tokens can be used without exceeding limit.

        Args:
            agent_name: Name of the agent
            tokens: Number of tokens

        Returns:
            True if within limits, False otherwise
        """
        with self._lock:
            token_window = self._token_windows.get(agent_name, deque())
            token_count = self._get_window_count(token_window, 60.0)
            token_limit = self.config.get_limit(agent_name, "tokens_per_minute")

            return token_count + tokens <= token_limit

    def record_tokens(self, agent_name: str, tokens: int) -> None:
        """Record token usage.

        Args:
            agent_name: Name of the agent
            tokens: Number of tokens used

        Raises:
            RateLimitExceededException: If token limit exceeded
        """
        with self._lock:
            if agent_name not in self._token_windows:
                self._token_windows[agent_name] = deque()

            token_count = self._get_window_count(self._token_windows[agent_name], 60.0)
            token_limit = self.config.get_limit(agent_name, "tokens_per_minute")

            if token_count + tokens > token_limit:
                raise RateLimitExceededException(
                    agent_name, token_count + tokens, token_limit, 60.0
                )

            self._add_to_window(self._token_windows[agent_name], tokens)

    def get_stats(self, agent_name: str) -> dict[str, int]:
        """Get current usage stats for an agent.

        Args:
            agent_name: Name of the agent

        Returns:
            Dictionary with current counts and limits
        """
        with self._lock:
            minute_window = self._minute_windows.get(agent_name, deque())
            hour_window = self._hour_windows.get(agent_name, deque())
            token_window = self._token_windows.get(agent_name, deque())

            return {
                "requests_last_minute": self._get_window_count(minute_window, 60.0),
                "requests_last_hour": self._get_window_count(hour_window, 3600.0),
                "tokens_last_minute": self._get_window_count(token_window, 60.0),
                "limit_requests_per_minute": self.config.get_limit(
                    agent_name, "requests_per_minute"
                ),
                "limit_requests_per_hour": self.config.get_limit(agent_name, "requests_per_hour"),
                "limit_tokens_per_minute": self.config.get_limit(agent_name, "tokens_per_minute"),
            }

    def reset(self, agent_name: str | None = None) -> None:
        """Reset rate limit tracking.

        Args:
            agent_name: Specific agent to reset, or None for all
        """
        with self._lock:
            if agent_name:
                self._minute_windows.pop(agent_name, None)
                self._hour_windows.pop(agent_name, None)
                self._token_windows.pop(agent_name, None)
            else:
                self._minute_windows.clear()
                self._hour_windows.clear()
                self._token_windows.clear()
