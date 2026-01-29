"""Loop detection for AI agent workflows."""

from typing import Any


class LoopDetectedException(Exception):
    """Raised when an infinite loop is detected in agent workflow.

    Attributes:
        ticket_id: The ticket/task that triggered the detection
        pattern: Description of the detected loop pattern
        suggestion: Suggested action to resolve the loop
    """

    def __init__(self, ticket_id: str, pattern: str, suggestion: str):
        self.ticket_id = ticket_id
        self.pattern = pattern
        self.suggestion = suggestion
        super().__init__(f"Loop detected for {ticket_id}: {pattern}. {suggestion}")


class LoopDetector:
    """Detects infinite loops in AI agent workflows.

    Tracks:
    - Stage visits per ticket (prevents endless rework)
    - Gate rejections per ticket (prevents endless rejection loops)
    - Transition patterns (detects ping-pong between stages)

    Example:
        detector = LoopDetector(max_stage_visits=3)

        detector.record_stage_visit("TASK-1", "design")
        detector.record_transition("TASK-1", "design", "development")

        # After too many rejections, raises LoopDetectedException
        for _ in range(10):
            detector.record_gate_rejection("TASK-1", "code_review")
    """

    def __init__(
        self,
        max_stage_visits: int = 3,
        max_gate_rejections: int = 5,
        max_ping_pong: int = 2,
    ):
        """Initialize loop detector.

        Args:
            max_stage_visits: Max times a ticket can visit the same stage
            max_gate_rejections: Max rejections at the same gate
            max_ping_pong: Max back-and-forth transitions before detection
        """
        self.max_stage_visits = max_stage_visits
        self.max_gate_rejections = max_gate_rejections
        self.max_ping_pong = max_ping_pong

        # Track: ticket_id -> stage -> visit count
        self._stage_visits: dict[str, dict[str, int]] = {}

        # Track: ticket_id -> gate_name -> rejection count
        self._gate_rejections: dict[str, dict[str, int]] = {}

        # Track: ticket_id -> (from, to) transitions for ping-pong detection
        self._transitions: dict[str, dict[tuple[str, str], int]] = {}

    def record_stage_visit(self, ticket_id: str, stage: str) -> None:
        """Record a ticket visiting a stage.

        Args:
            ticket_id: The ticket/task identifier
            stage: The stage being visited

        Raises:
            LoopDetectedException: If max visits exceeded
        """
        if ticket_id not in self._stage_visits:
            self._stage_visits[ticket_id] = {}

        self._stage_visits[ticket_id][stage] = self._stage_visits[ticket_id].get(stage, 0) + 1
        visit_count = self._stage_visits[ticket_id][stage]

        if visit_count > self.max_stage_visits:
            raise LoopDetectedException(
                ticket_id=ticket_id,
                pattern=f"Stage '{stage}' visited {visit_count} times (max: {self.max_stage_visits})",
                suggestion="Check design or implementation quality",
            )

    def record_transition(self, ticket_id: str, from_stage: str, to_stage: str) -> None:
        """Record a stage transition.

        Args:
            ticket_id: The ticket/task identifier
            from_stage: Source stage
            to_stage: Destination stage

        Raises:
            LoopDetectedException: If ping-pong pattern detected
        """
        if ticket_id not in self._transitions:
            self._transitions[ticket_id] = {}

        transition = (from_stage, to_stage)
        self._transitions[ticket_id][transition] = (
            self._transitions[ticket_id].get(transition, 0) + 1
        )

        # Check for ping-pong
        reverse = (to_stage, from_stage)
        forward_count = self._transitions[ticket_id].get(transition, 0)
        reverse_count = self._transitions[ticket_id].get(reverse, 0)

        if forward_count > self.max_ping_pong and reverse_count > self.max_ping_pong:
            raise LoopDetectedException(
                ticket_id=ticket_id,
                pattern=f"Ping-pong detected: {from_stage} <-> {to_stage} ({forward_count}x, {reverse_count}x)",
                suggestion="Review gate criteria or agent prompts",
            )

    def record_gate_rejection(self, ticket_id: str, gate_name: str) -> None:
        """Record a gate rejection.

        Args:
            ticket_id: The ticket/task identifier
            gate_name: Name of the gate that rejected

        Raises:
            LoopDetectedException: If max rejections exceeded
        """
        if ticket_id not in self._gate_rejections:
            self._gate_rejections[ticket_id] = {}

        self._gate_rejections[ticket_id][gate_name] = (
            self._gate_rejections[ticket_id].get(gate_name, 0) + 1
        )
        rejection_count = self._gate_rejections[ticket_id][gate_name]

        if rejection_count > self.max_gate_rejections:
            raise LoopDetectedException(
                ticket_id=ticket_id,
                pattern=f"Gate '{gate_name}' rejected {rejection_count} times (max: {self.max_gate_rejections})",
                suggestion="Escalate to human review or split ticket",
            )

    def get_stats(self, ticket_id: str) -> dict[str, Any]:
        """Get loop detection stats for a ticket.

        Args:
            ticket_id: The ticket/task identifier

        Returns:
            Dictionary with stage visits, gate rejections, and transitions
        """
        return {
            "stage_visits": self._stage_visits.get(ticket_id, {}),
            "gate_rejections": self._gate_rejections.get(ticket_id, {}),
            "transitions": {
                f"{k[0]}->{k[1]}": v for k, v in self._transitions.get(ticket_id, {}).items()
            },
        }

    def get_all_stats(self) -> dict[str, dict[str, Any]]:
        """Get loop detection stats for all tickets."""
        all_tickets = (
            set(self._stage_visits.keys())
            | set(self._gate_rejections.keys())
            | set(self._transitions.keys())
        )
        return {ticket_id: self.get_stats(ticket_id) for ticket_id in all_tickets}

    def reset(self, ticket_id: str | None = None) -> None:
        """Reset tracking for a ticket or all tickets.

        Args:
            ticket_id: Specific ticket to reset, or None for all
        """
        if ticket_id:
            self._stage_visits.pop(ticket_id, None)
            self._gate_rejections.pop(ticket_id, None)
            self._transitions.pop(ticket_id, None)
        else:
            self._stage_visits.clear()
            self._gate_rejections.clear()
            self._transitions.clear()
