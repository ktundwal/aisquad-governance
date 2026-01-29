"""Emergency stop mechanism for AI agents."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


class KillSwitchActivatedException(Exception):
    """Raised when kill switch is activated."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Kill switch activated: {reason}")


@dataclass
class KillSwitchEvent:
    """Record of a kill switch activation."""

    timestamp: datetime
    reason: str
    triggered_by: str
    tasks_cancelled: int


class KillSwitch:
    """Emergency stop mechanism for AI agent systems.

    Provides graceful shutdown of registered asyncio tasks
    when emergency stop is needed.

    Example:
        kill_switch = KillSwitch(graceful_timeout=30.0)

        # Register tasks
        task = asyncio.create_task(agent_work())
        kill_switch.register_task(task)

        # Check before critical operations
        kill_switch.check()  # Raises if active

        # Emergency stop
        await kill_switch.activate("Budget exceeded", "budget_monitor")
    """

    def __init__(
        self,
        on_kill: Callable[[str, str], None] | None = None,
        graceful_timeout: float = 30.0,
    ):
        """Initialize kill switch.

        Args:
            on_kill: Callback when kill switch activated (reason, triggered_by)
            graceful_timeout: Seconds to wait for graceful task cancellation
        """
        self.on_kill = on_kill
        self.graceful_timeout = graceful_timeout

        self._active = False
        self._kill_reason: str | None = None
        self._kill_time: datetime | None = None
        self._triggered_by: str | None = None
        self._running_tasks: set[asyncio.Task[Any]] = set()
        self._events: list[KillSwitchEvent] = []

    def register_task(self, task: asyncio.Task[Any]) -> None:
        """Register a task to be cancelled on kill switch activation.

        Args:
            task: asyncio Task to track
        """
        self._running_tasks.add(task)
        task.add_done_callback(lambda t: self._running_tasks.discard(t))

    async def activate(self, reason: str, triggered_by: str = "manual") -> None:
        """Activate kill switch - stops all registered tasks gracefully.

        Args:
            reason: Why the kill switch was activated
            triggered_by: What triggered the activation
        """
        if self._active:
            return  # Already active

        self._active = True
        self._kill_reason = reason
        self._kill_time = datetime.now(UTC)
        self._triggered_by = triggered_by

        tasks_to_cancel = len(self._running_tasks)

        # Record event
        self._events.append(
            KillSwitchEvent(
                timestamp=self._kill_time,
                reason=reason,
                triggered_by=triggered_by,
                tasks_cancelled=tasks_to_cancel,
            )
        )

        # Notify callback
        if self.on_kill:
            try:
                if asyncio.iscoroutinefunction(self.on_kill):
                    await self.on_kill(reason, triggered_by)
                else:
                    self.on_kill(reason, triggered_by)
            except Exception:
                pass  # Don't let callback failures prevent shutdown

        # Cancel all running tasks
        for task in list(self._running_tasks):
            if not task.done():
                task.cancel()

        # Wait for graceful shutdown
        if self._running_tasks:
            try:
                await asyncio.wait(self._running_tasks, timeout=self.graceful_timeout)
            except Exception:
                pass

    def check(self) -> None:
        """Check kill switch status - raises if active.

        Raises:
            KillSwitchActivatedException: If kill switch is active
        """
        if self._active:
            raise KillSwitchActivatedException(self._kill_reason or "Unknown reason")

    def is_active(self) -> bool:
        """Check if kill switch is currently active."""
        return self._active

    def reset(self) -> None:
        """Reset kill switch (for testing or recovery)."""
        self._active = False
        self._kill_reason = None
        self._kill_time = None
        self._triggered_by = None
        self._running_tasks.clear()

    def get_status(self) -> dict[str, Any]:
        """Get current kill switch status."""
        return {
            "active": self._active,
            "reason": self._kill_reason,
            "triggered_at": self._kill_time.isoformat() if self._kill_time else None,
            "triggered_by": self._triggered_by,
            "running_tasks": len(self._running_tasks),
            "events": [
                {
                    "timestamp": e.timestamp.isoformat(),
                    "reason": e.reason,
                    "triggered_by": e.triggered_by,
                    "tasks_cancelled": e.tasks_cancelled,
                }
                for e in self._events
            ],
        }

    def get_events(self) -> list[KillSwitchEvent]:
        """Get all kill switch events."""
        return list(self._events)
