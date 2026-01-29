"""Audit logging for AI agent actions."""

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass
class AuditEntry:
    """A single audit log entry.

    Attributes:
        timestamp: When the action occurred (ISO format)
        agent: Name of the agent performing the action
        action: Type of action (e.g., "file_write", "api_call")
        target: Target of the action (e.g., file path, API endpoint)
        ticket_id: Associated ticket/task (optional)
        rationale: Why the agent took this action
        inputs: Input data/parameters
        outputs: Output data/results
        duration_ms: How long the action took
        success: Whether the action succeeded
        error: Error message if failed
    """

    timestamp: str
    agent: str
    action: str
    target: str | None = None
    ticket_id: str | None = None
    rationale: str | None = None
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    duration_ms: float | None = None
    success: bool = True
    error: str | None = None


class AuditLog:
    """Immutable audit log for agent actions.

    Records all agent actions with context, rationale, and results.
    Supports both in-memory and file-based storage.

    Example:
        audit = AuditLog(storage_path="./audit")

        # Record an action
        audit.record(
            agent="senior_dev",
            action="file_write",
            target="src/main.py",
            rationale="Implementing user auth per TASK-1",
            inputs={"lines_added": 45},
            outputs={"success": True}
        )

        # Query history
        history = audit.get_agent_history("senior_dev", limit=10)
        ticket_actions = audit.get_ticket_history("TASK-1")
    """

    def __init__(
        self,
        storage_path: str | Path | None = None,
        max_memory_entries: int = 10000,
    ):
        """Initialize audit log.

        Args:
            storage_path: Directory for persistent storage (optional)
            max_memory_entries: Max entries to keep in memory
        """
        self.storage_path = Path(storage_path) if storage_path else None
        self.max_memory_entries = max_memory_entries

        self._entries: list[AuditEntry] = []
        self._by_agent: dict[str, list[int]] = {}  # agent -> entry indices
        self._by_ticket: dict[str, list[int]] = {}  # ticket -> entry indices
        self._by_action: dict[str, list[int]] = {}  # action -> entry indices

        if self.storage_path:
            self.storage_path.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        agent: str,
        action: str,
        target: str | None = None,
        ticket_id: str | None = None,
        rationale: str | None = None,
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, Any] | None = None,
        duration_ms: float | None = None,
        success: bool = True,
        error: str | None = None,
    ) -> AuditEntry:
        """Record an action in the audit log.

        Args:
            agent: Name of the agent
            action: Type of action
            target: Target of the action
            ticket_id: Associated ticket
            rationale: Why this action was taken
            inputs: Input data
            outputs: Output data
            duration_ms: Duration in milliseconds
            success: Whether action succeeded
            error: Error message if failed

        Returns:
            The created AuditEntry
        """
        entry = AuditEntry(
            timestamp=datetime.now(UTC).isoformat(),
            agent=agent,
            action=action,
            target=target,
            ticket_id=ticket_id,
            rationale=rationale,
            inputs=inputs or {},
            outputs=outputs or {},
            duration_ms=duration_ms,
            success=success,
            error=error,
        )

        # Add to memory
        idx = len(self._entries)
        self._entries.append(entry)

        # Index by agent
        if agent not in self._by_agent:
            self._by_agent[agent] = []
        self._by_agent[agent].append(idx)

        # Index by ticket
        if ticket_id:
            if ticket_id not in self._by_ticket:
                self._by_ticket[ticket_id] = []
            self._by_ticket[ticket_id].append(idx)

        # Index by action
        if action not in self._by_action:
            self._by_action[action] = []
        self._by_action[action].append(idx)

        # Persist if storage configured
        if self.storage_path:
            self._persist_entry(entry)

        # Trim memory if needed
        if len(self._entries) > self.max_memory_entries:
            self._trim_memory()

        return entry

    def _persist_entry(self, entry: AuditEntry) -> None:
        """Persist entry to storage."""
        if not self.storage_path:
            return

        # Use date-based files
        date_str = entry.timestamp[:10]  # YYYY-MM-DD
        file_path = self.storage_path / f"audit_{date_str}.jsonl"

        with open(file_path, "a") as f:
            f.write(json.dumps(asdict(entry)) + "\n")

    def _trim_memory(self) -> None:
        """Trim oldest entries from memory."""
        # Keep last half of entries
        keep_from = len(self._entries) // 2
        self._entries = self._entries[keep_from:]

        # Rebuild indices
        self._by_agent.clear()
        self._by_ticket.clear()
        self._by_action.clear()

        for idx, entry in enumerate(self._entries):
            if entry.agent not in self._by_agent:
                self._by_agent[entry.agent] = []
            self._by_agent[entry.agent].append(idx)

            if entry.ticket_id:
                if entry.ticket_id not in self._by_ticket:
                    self._by_ticket[entry.ticket_id] = []
                self._by_ticket[entry.ticket_id].append(idx)

            if entry.action not in self._by_action:
                self._by_action[entry.action] = []
            self._by_action[entry.action].append(idx)

    def get_agent_history(self, agent: str, limit: int | None = None) -> list[AuditEntry]:
        """Get action history for an agent.

        Args:
            agent: Agent name
            limit: Max entries to return (newest first)

        Returns:
            List of AuditEntry objects
        """
        indices = self._by_agent.get(agent, [])
        if limit:
            indices = indices[-limit:]
        return [self._entries[i] for i in reversed(indices)]

    def get_ticket_history(self, ticket_id: str, limit: int | None = None) -> list[AuditEntry]:
        """Get action history for a ticket.

        Args:
            ticket_id: Ticket identifier
            limit: Max entries to return (newest first)

        Returns:
            List of AuditEntry objects
        """
        indices = self._by_ticket.get(ticket_id, [])
        if limit:
            indices = indices[-limit:]
        return [self._entries[i] for i in reversed(indices)]

    def get_action_history(self, action: str, limit: int | None = None) -> list[AuditEntry]:
        """Get history for a specific action type.

        Args:
            action: Action type
            limit: Max entries to return (newest first)

        Returns:
            List of AuditEntry objects
        """
        indices = self._by_action.get(action, [])
        if limit:
            indices = indices[-limit:]
        return [self._entries[i] for i in reversed(indices)]

    def get_recent(self, limit: int = 100) -> list[AuditEntry]:
        """Get most recent entries.

        Args:
            limit: Max entries to return

        Returns:
            List of AuditEntry objects (newest first)
        """
        return list(reversed(self._entries[-limit:]))

    def get_failures(self, limit: int | None = None) -> list[AuditEntry]:
        """Get failed actions.

        Args:
            limit: Max entries to return (newest first)

        Returns:
            List of failed AuditEntry objects
        """
        failures = [e for e in self._entries if not e.success]
        if limit:
            failures = failures[-limit:]
        return list(reversed(failures))

    def search(
        self,
        agent: str | None = None,
        action: str | None = None,
        ticket_id: str | None = None,
        success: bool | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 100,
    ) -> list[AuditEntry]:
        """Search audit log with filters.

        Args:
            agent: Filter by agent
            action: Filter by action type
            ticket_id: Filter by ticket
            success: Filter by success status
            since: Filter entries after this timestamp (ISO format)
            until: Filter entries before this timestamp (ISO format)
            limit: Max entries to return

        Returns:
            List of matching AuditEntry objects (newest first)
        """
        results = []

        for entry in reversed(self._entries):
            if agent and entry.agent != agent:
                continue
            if action and entry.action != action:
                continue
            if ticket_id and entry.ticket_id != ticket_id:
                continue
            if success is not None and entry.success != success:
                continue
            if since and entry.timestamp < since:
                continue
            if until and entry.timestamp > until:
                continue

            results.append(entry)
            if len(results) >= limit:
                break

        return results

    def get_stats(self) -> dict[str, Any]:
        """Get audit log statistics.

        Returns:
            Dictionary with counts and summaries
        """
        total = len(self._entries)
        failures = sum(1 for e in self._entries if not e.success)

        return {
            "total_entries": total,
            "failures": failures,
            "success_rate": (total - failures) / total if total > 0 else 1.0,
            "by_agent": {agent: len(indices) for agent, indices in self._by_agent.items()},
            "by_action": {action: len(indices) for action, indices in self._by_action.items()},
            "by_ticket": {ticket: len(indices) for ticket, indices in self._by_ticket.items()},
        }

    def export(self, path: str | Path) -> int:
        """Export all entries to a JSON file.

        Args:
            path: Output file path

        Returns:
            Number of entries exported
        """
        path = Path(path)
        with open(path, "w") as f:
            json.dump([asdict(e) for e in self._entries], f, indent=2)
        return len(self._entries)

    def load_from_storage(self, days: int = 7) -> int:
        """Load entries from persistent storage.

        Args:
            days: Load entries from last N days

        Returns:
            Number of entries loaded
        """
        if not self.storage_path:
            return 0

        loaded = 0
        today = datetime.now(UTC)

        for _ in range(days):
            date = today.replace(hour=0, minute=0, second=0, microsecond=0)
            date_str = date.isoformat()[:10]
            file_path = self.storage_path / f"audit_{date_str}.jsonl"

            if file_path.exists():
                with open(file_path) as f:
                    for line in f:
                        data = json.loads(line)
                        entry = AuditEntry(**data)
                        idx = len(self._entries)
                        self._entries.append(entry)

                        if entry.agent not in self._by_agent:
                            self._by_agent[entry.agent] = []
                        self._by_agent[entry.agent].append(idx)

                        if entry.ticket_id:
                            if entry.ticket_id not in self._by_ticket:
                                self._by_ticket[entry.ticket_id] = []
                            self._by_ticket[entry.ticket_id].append(idx)

                        if entry.action not in self._by_action:
                            self._by_action[entry.action] = []
                        self._by_action[entry.action].append(idx)

                        loaded += 1

        return loaded

    def clear(self) -> None:
        """Clear all entries from memory (does not delete storage)."""
        self._entries.clear()
        self._by_agent.clear()
        self._by_ticket.clear()
        self._by_action.clear()
