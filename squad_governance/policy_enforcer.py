"""Central policy enforcement for AI agents."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .agent_policy import AgentPolicy, get_policy, load_policies_from_directory
from .audit_log import AuditLog
from .budget_monitor import BudgetConfig, BudgetExceededException, BudgetMonitor
from .circuit_breaker import CircuitBreaker
from .loop_detector import LoopDetector
from .rate_limiter import RateLimitConfig, RateLimiter, RateLimitExceededException
from .time_box import TimeBox, TimeBoxExceededException


class PolicyDecision(Enum):
    """Result of a policy check."""

    ALLOW = "allow"
    DENY = "deny"
    ESCALATE = "escalate"
    WARN = "warn"


@dataclass
class PolicyResult:
    """Result of policy enforcement.

    Attributes:
        decision: The policy decision
        allowed: Shorthand for decision == ALLOW
        denied: Shorthand for decision == DENY
        escalate: Shorthand for decision == ESCALATE
        reason: Explanation of the decision
        violations: List of violated policies
        warnings: List of policy warnings
    """

    decision: PolicyDecision
    reason: str
    violations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.decision == PolicyDecision.ALLOW

    @property
    def denied(self) -> bool:
        return self.decision == PolicyDecision.DENY

    @property
    def escalate(self) -> bool:
        return self.decision == PolicyDecision.ESCALATE


class PolicyEnforcer:
    """Central enforcement point for all governance policies.

    Combines budget monitoring, rate limiting, circuit breakers,
    loop detection, and time boxing into a unified enforcement layer.

    Example:
        enforcer = PolicyEnforcer()

        # Check before action
        result = enforcer.check_action(
            agent="senior_dev",
            action="file_write",
            context={"path": "src/main.py"}
        )

        if result.allowed:
            # Execute action
            pass
        elif result.escalate:
            # Request human review
            pass
        else:
            # Action blocked
            print(f"Denied: {result.reason}")

        # Record after action
        enforcer.record_action(
            agent="senior_dev",
            action="file_write",
            success=True,
            cost=0.05
        )
    """

    def __init__(
        self,
        policies: dict[str, AgentPolicy] | None = None,
        budget_config: BudgetConfig | None = None,
        rate_limit_config: RateLimitConfig | None = None,
        audit_path: str | None = None,
        on_escalate: Any | None = None,
    ):
        """Initialize policy enforcer.

        Args:
            policies: Agent policies (uses defaults if None)
            budget_config: Budget configuration
            rate_limit_config: Rate limit configuration
            audit_path: Path for audit log storage
            on_escalate: Callback(agent, reason, context) for escalations
        """
        self.policies = policies or {}
        self.on_escalate = on_escalate

        # Initialize governance components
        self.budget_monitor = BudgetMonitor(config=budget_config)
        self.rate_limiter = RateLimiter(config=rate_limit_config)
        self.circuit_breaker = CircuitBreaker()
        self.loop_detector = LoopDetector()
        self.time_box = TimeBox()
        self.audit_log = AuditLog(storage_path=audit_path)

    @classmethod
    def from_skill(cls, skill_name: str = "governance") -> "PolicyEnforcer":
        """Create enforcer loading policies from squad-skills.

        Args:
            skill_name: Name of the governance skill

        Returns:
            PolicyEnforcer with loaded policies
        """
        # Try to load from squad-skills
        try:
            from squad_skills import load_skill

            skill = load_skill(skill_name)
            if hasattr(skill, "resources") and skill.resources.templates:
                policies_path = skill.resources.templates / "policies"
                if policies_path.exists():
                    policies = load_policies_from_directory(policies_path)
                    return cls(policies=policies)
        except ImportError:
            pass

        # Fall back to defaults
        return cls()

    def get_policy(self, agent_name: str) -> AgentPolicy:
        """Get policy for an agent.

        Args:
            agent_name: Name of the agent

        Returns:
            AgentPolicy for the agent
        """
        if agent_name in self.policies:
            return self.policies[agent_name]
        return get_policy(agent_name)

    def check_action(
        self,
        agent: str,
        action: str,
        ticket_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> PolicyResult:
        """Check if an action is allowed by policies.

        Args:
            agent: Agent name
            action: Action type
            ticket_id: Associated ticket
            context: Additional context

        Returns:
            PolicyResult with decision and details
        """
        policy = self.get_policy(agent)
        violations: list[str] = []
        warnings: list[str] = []

        # Check rate limit
        if not self.rate_limiter.can_acquire(agent):
            violations.append(f"Rate limit exceeded for {agent}")

        # Check circuit breaker
        circuit_name = f"{agent}:{action}"
        if not self.circuit_breaker.can_call(circuit_name):
            violations.append(f"Circuit breaker open for {circuit_name}")

        # Check time box (if ticket specified)
        if ticket_id:
            try:
                self.time_box.check(ticket_id)
            except TimeBoxExceededException as e:
                violations.append(f"Time box exceeded: {e}")

        # Check budget remaining
        remaining = self.budget_monitor.get_remaining_budget(agent)
        if remaining <= 0:
            violations.append(f"Budget exhausted for {agent}")
        elif remaining < policy.max_cost_usd * 0.2:  # Less than 20% remaining
            warnings.append(f"Budget low for {agent}: ${remaining:.2f} remaining")

        # Check tool allowlist
        if policy.tools and action.startswith("Bash"):
            # Extract command from Bash action
            cmd = context.get("command", "") if context else ""
            tool_allowed = (
                any(
                    t.startswith("Bash(") and self._matches_tool_pattern(cmd, t)
                    for t in policy.tools
                )
                or "Bash" in policy.tools
            )
            if not tool_allowed:
                violations.append(f"Tool not allowed for {agent}: {action}")

        # Determine decision
        if violations:
            # Check if this warrants escalation vs hard deny
            if any("budget" in v.lower() or "time" in v.lower() for v in violations):
                decision = PolicyDecision.ESCALATE
                reason = "Policy violations require human review"
                if self.on_escalate:
                    self.on_escalate(agent, reason, {"violations": violations})
            else:
                decision = PolicyDecision.DENY
                reason = "; ".join(violations)
        elif warnings:
            decision = PolicyDecision.WARN
            reason = "; ".join(warnings)
        else:
            decision = PolicyDecision.ALLOW
            reason = "All policies satisfied"

        return PolicyResult(
            decision=decision,
            reason=reason,
            violations=violations,
            warnings=warnings,
        )

    def _matches_tool_pattern(self, command: str, pattern: str) -> bool:
        """Check if command matches a tool pattern like Bash(pytest*)."""
        if not pattern.startswith("Bash("):
            return False

        # Extract pattern inside Bash()
        inner = pattern[5:-1]  # Remove "Bash(" and ")"
        if inner.endswith("*"):
            return command.startswith(inner[:-1])
        return command == inner

    def record_action(
        self,
        agent: str,
        action: str,
        success: bool,
        cost: float = 0.0,
        ticket_id: str | None = None,
        rationale: str | None = None,
        inputs: dict[str, Any] | None = None,
        outputs: dict[str, Any] | None = None,
        duration_ms: float | None = None,
        error: str | None = None,
    ) -> None:
        """Record an action after execution.

        Updates all governance components with the action result.

        Args:
            agent: Agent name
            action: Action type
            success: Whether action succeeded
            cost: Cost in USD
            ticket_id: Associated ticket
            rationale: Why the action was taken
            inputs: Input data
            outputs: Output data
            duration_ms: Duration in milliseconds
            error: Error message if failed
        """
        circuit_name = f"{agent}:{action}"

        # Record in audit log
        self.audit_log.record(
            agent=agent,
            action=action,
            ticket_id=ticket_id,
            rationale=rationale,
            inputs=inputs or {},
            outputs=outputs or {},
            duration_ms=duration_ms,
            success=success,
            error=error,
        )

        # Update rate limiter
        try:
            self.rate_limiter.acquire(agent)
        except RateLimitExceededException:
            pass  # Already recorded

        # Update circuit breaker
        if success:
            self.circuit_breaker.record_success(circuit_name)
        else:
            self.circuit_breaker.record_failure(circuit_name)

        # Update budget
        if cost > 0:
            try:
                self.budget_monitor.record_cost(agent, cost, ticket_id)
            except (BudgetExceededException, Exception):
                pass  # Will be caught on next check

    def record_stage_transition(
        self,
        ticket_id: str,
        from_stage: str,
        to_stage: str,
    ) -> None:
        """Record a workflow stage transition.

        Args:
            ticket_id: Ticket identifier
            from_stage: Source stage
            to_stage: Destination stage

        Raises:
            LoopDetectedException: If loop detected
        """
        self.loop_detector.record_transition(ticket_id, from_stage, to_stage)
        self.loop_detector.record_stage_visit(ticket_id, to_stage)

    def record_gate_rejection(self, ticket_id: str, gate_name: str) -> None:
        """Record a quality gate rejection.

        Args:
            ticket_id: Ticket identifier
            gate_name: Name of the gate

        Raises:
            LoopDetectedException: If too many rejections
        """
        self.loop_detector.record_gate_rejection(ticket_id, gate_name)

    def start_ticket(self, ticket_id: str) -> None:
        """Start tracking a ticket.

        Args:
            ticket_id: Ticket identifier
        """
        self.time_box.start_ticket(ticket_id)

    def start_stage(self, ticket_id: str, stage: str) -> None:
        """Start tracking a stage.

        Args:
            ticket_id: Ticket identifier
            stage: Stage name
        """
        self.time_box.start_stage(ticket_id, stage)

    def end_ticket(self, ticket_id: str) -> None:
        """End tracking a ticket.

        Args:
            ticket_id: Ticket identifier
        """
        self.time_box.end_ticket(ticket_id)
        self.loop_detector.reset(ticket_id)

    def end_stage(self, ticket_id: str, stage: str) -> None:
        """End tracking a stage.

        Args:
            ticket_id: Ticket identifier
            stage: Stage name
        """
        self.time_box.end_stage(ticket_id, stage)

    def get_report(self) -> dict[str, Any]:
        """Get comprehensive governance report.

        Returns:
            Dictionary with all governance stats
        """
        return {
            "budget": self.budget_monitor.get_report(),
            "circuits": {
                name: {
                    "state": stats.state.value,
                    "failures": stats.failure_count,
                    "total_calls": stats.total_calls,
                }
                for name, stats in self.circuit_breaker.get_all_stats().items()
            },
            "loop_detection": self.loop_detector.get_all_stats(),
            "time_box": self.time_box.get_stats(),
            "audit": self.audit_log.get_stats(),
        }

    def reset(self) -> None:
        """Reset all governance state."""
        self.budget_monitor.reset()
        self.rate_limiter.reset()
        self.circuit_breaker.reset()
        self.loop_detector.reset()
        self.time_box.reset()
        self.audit_log.clear()
