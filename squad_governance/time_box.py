"""Time boxing for AI agent task limits."""

import time
from dataclasses import dataclass, field
from typing import Any


class TimeBoxExceededException(Exception):
    """Raised when time box limit is exceeded."""

    def __init__(
        self,
        scope: str,
        scope_id: str,
        elapsed_seconds: float,
        limit_seconds: float,
    ):
        self.scope = scope
        self.scope_id = scope_id
        self.elapsed_seconds = elapsed_seconds
        self.limit_seconds = limit_seconds
        super().__init__(
            f"Time box exceeded for {scope} '{scope_id}': "
            f"{elapsed_seconds:.1f}s elapsed (limit: {limit_seconds:.1f}s)"
        )


@dataclass
class TimeBoxConfig:
    """Time box configuration.

    Attributes:
        per_ticket_seconds: Max seconds per ticket (default 30 min)
        per_stage_seconds: Max seconds per stage (dict or default)
        session_seconds: Max seconds for entire session (default 4 hours)
        default_stage_seconds: Default if stage not in per_stage_seconds
        warning_threshold: Warn at this fraction of limit (default 0.8)
    """

    per_ticket_seconds: float = 1800.0  # 30 min
    per_stage_seconds: dict[str, float] = field(default_factory=dict)
    session_seconds: float = 14400.0  # 4 hours
    default_stage_seconds: float = 600.0  # 10 min
    warning_threshold: float = 0.8

    def get_stage_limit(self, stage: str) -> float:
        """Get time limit for a stage."""
        return self.per_stage_seconds.get(stage, self.default_stage_seconds)


@dataclass
class TimeBoxEntry:
    """Tracking entry for a time box."""

    start_time: float
    limit_seconds: float
    warned: bool = False


class TimeBox:
    """Time boxing to prevent endless agent work.

    Tracks time spent on tickets, stages, and sessions,
    raising exceptions when limits are exceeded.

    Example:
        time_box = TimeBox(
            per_ticket_seconds=1800,  # 30 min
            per_stage_seconds={"design": 600, "development": 1200},
            session_seconds=14400  # 4 hours
        )

        time_box.start_session()
        time_box.start_ticket("TASK-1")
        time_box.start_stage("TASK-1", "design")

        # ... work happens ...

        time_box.check("TASK-1")  # Raises if any limit exceeded
        time_box.end_stage("TASK-1", "design")
        time_box.end_ticket("TASK-1")
    """

    def __init__(
        self,
        per_ticket_seconds: float = 1800.0,
        per_stage_seconds: dict[str, float] | None = None,
        session_seconds: float = 14400.0,
        on_warning: Any | None = None,
    ):
        """Initialize time box.

        Args:
            per_ticket_seconds: Max seconds per ticket
            per_stage_seconds: Max seconds per stage
            session_seconds: Max seconds for session
            on_warning: Callback(scope, scope_id, elapsed, limit)
        """
        self.config = TimeBoxConfig(
            per_ticket_seconds=per_ticket_seconds,
            per_stage_seconds=per_stage_seconds or {},
            session_seconds=session_seconds,
        )
        self.on_warning = on_warning

        self._session_start: float | None = None
        self._session_warned: bool = False

        # ticket_id -> TimeBoxEntry
        self._tickets: dict[str, TimeBoxEntry] = {}

        # (ticket_id, stage) -> TimeBoxEntry
        self._stages: dict[tuple[str, str], TimeBoxEntry] = {}

    def start_session(self) -> None:
        """Start timing the session."""
        self._session_start = time.monotonic()
        self._session_warned = False

    def start_ticket(self, ticket_id: str) -> None:
        """Start timing a ticket.

        Args:
            ticket_id: Ticket identifier
        """
        self._tickets[ticket_id] = TimeBoxEntry(
            start_time=time.monotonic(),
            limit_seconds=self.config.per_ticket_seconds,
        )

    def start_stage(self, ticket_id: str, stage: str) -> None:
        """Start timing a stage.

        Args:
            ticket_id: Ticket identifier
            stage: Stage name
        """
        self._stages[(ticket_id, stage)] = TimeBoxEntry(
            start_time=time.monotonic(),
            limit_seconds=self.config.get_stage_limit(stage),
        )

    def end_ticket(self, ticket_id: str) -> float:
        """End timing a ticket.

        Args:
            ticket_id: Ticket identifier

        Returns:
            Total seconds spent on ticket
        """
        entry = self._tickets.pop(ticket_id, None)
        if entry:
            return time.monotonic() - entry.start_time
        return 0.0

    def end_stage(self, ticket_id: str, stage: str) -> float:
        """End timing a stage.

        Args:
            ticket_id: Ticket identifier
            stage: Stage name

        Returns:
            Total seconds spent on stage
        """
        key = (ticket_id, stage)
        entry = self._stages.pop(key, None)
        if entry:
            return time.monotonic() - entry.start_time
        return 0.0

    def _check_and_warn(self, scope: str, scope_id: str, entry: TimeBoxEntry) -> None:
        """Check time box and issue warning if needed."""
        elapsed = time.monotonic() - entry.start_time
        threshold = entry.limit_seconds * self.config.warning_threshold

        if not entry.warned and elapsed >= threshold:
            entry.warned = True
            if self.on_warning:
                try:
                    self.on_warning(scope, scope_id, elapsed, entry.limit_seconds)
                except Exception:
                    pass

        if elapsed >= entry.limit_seconds:
            raise TimeBoxExceededException(scope, scope_id, elapsed, entry.limit_seconds)

    def check(self, ticket_id: str | None = None) -> None:
        """Check all relevant time boxes.

        Args:
            ticket_id: Specific ticket to check (also checks session)

        Raises:
            TimeBoxExceededException: If any limit exceeded
        """
        # Check session
        if self._session_start is not None:
            elapsed = time.monotonic() - self._session_start
            threshold = self.config.session_seconds * self.config.warning_threshold

            if not self._session_warned and elapsed >= threshold:
                self._session_warned = True
                if self.on_warning:
                    try:
                        self.on_warning("session", "current", elapsed, self.config.session_seconds)
                    except Exception:
                        pass

            if elapsed >= self.config.session_seconds:
                raise TimeBoxExceededException(
                    "session", "current", elapsed, self.config.session_seconds
                )

        # Check specific ticket
        if ticket_id:
            if ticket_id in self._tickets:
                self._check_and_warn("ticket", ticket_id, self._tickets[ticket_id])

            # Check active stages for this ticket
            for (tid, stage), entry in self._stages.items():
                if tid == ticket_id:
                    self._check_and_warn("stage", f"{ticket_id}/{stage}", entry)

    def check_all(self) -> None:
        """Check all active time boxes.

        Raises:
            TimeBoxExceededException: If any limit exceeded
        """
        self.check(None)

        for ticket_id, entry in self._tickets.items():
            self._check_and_warn("ticket", ticket_id, entry)

        for (ticket_id, stage), entry in self._stages.items():
            self._check_and_warn("stage", f"{ticket_id}/{stage}", entry)

    def get_elapsed(self, ticket_id: str) -> dict[str, float]:
        """Get elapsed times for a ticket.

        Args:
            ticket_id: Ticket identifier

        Returns:
            Dictionary with elapsed times for ticket and stages
        """
        result: dict[str, float] = {}

        if ticket_id in self._tickets:
            result["ticket"] = time.monotonic() - self._tickets[ticket_id].start_time

        for (tid, stage), entry in self._stages.items():
            if tid == ticket_id:
                result[f"stage/{stage}"] = time.monotonic() - entry.start_time

        return result

    def get_remaining(self, ticket_id: str) -> dict[str, float]:
        """Get remaining times for a ticket.

        Args:
            ticket_id: Ticket identifier

        Returns:
            Dictionary with remaining times for ticket and stages
        """
        result: dict[str, float] = {}

        if ticket_id in self._tickets:
            entry = self._tickets[ticket_id]
            elapsed = time.monotonic() - entry.start_time
            result["ticket"] = max(0, entry.limit_seconds - elapsed)

        for (tid, stage), entry in self._stages.items():
            if tid == ticket_id:
                elapsed = time.monotonic() - entry.start_time
                result[f"stage/{stage}"] = max(0, entry.limit_seconds - elapsed)

        return result

    def get_session_remaining(self) -> float | None:
        """Get remaining session time.

        Returns:
            Remaining seconds, or None if session not started
        """
        if self._session_start is None:
            return None

        elapsed = time.monotonic() - self._session_start
        return max(0, self.config.session_seconds - elapsed)

    def get_stats(self) -> dict[str, Any]:
        """Get comprehensive time box statistics."""
        now = time.monotonic()

        session_elapsed = None
        if self._session_start:
            session_elapsed = now - self._session_start

        return {
            "session": {
                "elapsed": session_elapsed,
                "limit": self.config.session_seconds,
                "remaining": self.get_session_remaining(),
            },
            "tickets": {
                tid: {
                    "elapsed": now - entry.start_time,
                    "limit": entry.limit_seconds,
                    "remaining": max(0, entry.limit_seconds - (now - entry.start_time)),
                }
                for tid, entry in self._tickets.items()
            },
            "stages": {
                f"{tid}/{stage}": {
                    "elapsed": now - entry.start_time,
                    "limit": entry.limit_seconds,
                    "remaining": max(0, entry.limit_seconds - (now - entry.start_time)),
                }
                for (tid, stage), entry in self._stages.items()
            },
        }

    def reset(self) -> None:
        """Reset all time tracking."""
        self._session_start = None
        self._session_warned = False
        self._tickets.clear()
        self._stages.clear()
