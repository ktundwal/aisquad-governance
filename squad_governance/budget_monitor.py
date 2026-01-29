"""Budget monitoring and cost control for AI agents."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


class BudgetExceededException(Exception):
    """Raised when an agent exceeds its budget."""

    def __init__(self, agent_name: str, spent: float, budget: float):
        self.agent_name = agent_name
        self.spent = spent
        self.budget = budget
        super().__init__(f"Agent {agent_name} exceeded budget: ${spent:.2f} / ${budget:.2f}")


class GlobalBudgetExceededException(Exception):
    """Raised when global budget is exceeded."""

    def __init__(self, spent: float, budget: float):
        self.spent = spent
        self.budget = budget
        super().__init__(f"Global budget exceeded: ${spent:.2f} / ${budget:.2f}")


@dataclass
class BudgetConfig:
    """Budget configuration for AI agents.

    Attributes:
        global_budget_usd: Total budget across all agents
        warning_threshold: Fraction of budget that triggers warning (0.0-1.0)
        per_agent_budget_usd: Budget per agent name
        default_agent_budget_usd: Default budget for unlisted agents
    """

    global_budget_usd: float = 100.0
    warning_threshold: float = 0.8
    per_agent_budget_usd: dict[str, float] = field(default_factory=dict)
    default_agent_budget_usd: float = 10.0

    def get_agent_budget(self, agent_name: str) -> float:
        """Get budget for an agent, with default fallback."""
        return self.per_agent_budget_usd.get(agent_name, self.default_agent_budget_usd)


class BudgetMonitor:
    """Monitors and enforces budget constraints for AI agents.

    Tracks spending per agent and globally, with configurable
    warning thresholds and callbacks.

    Example:
        config = BudgetConfig(
            global_budget_usd=100.0,
            per_agent_budget_usd={"researcher": 20.0}
        )
        monitor = BudgetMonitor(
            config,
            on_warning=lambda a, s, b: print(f"Warning: {a}")
        )
        monitor.record_cost("researcher", 5.50)
    """

    def __init__(
        self,
        config: BudgetConfig | None = None,
        on_warning: Callable[[str, float, float], None] | None = None,
        on_exceeded: Callable[[str, float, float], None] | None = None,
    ):
        """Initialize budget monitor.

        Args:
            config: Budget configuration (uses defaults if None)
            on_warning: Callback when warning threshold reached (agent, spent, budget)
            on_exceeded: Callback when budget exceeded (agent, spent, budget)
        """
        self.config = config or BudgetConfig()
        self.on_warning = on_warning
        self.on_exceeded = on_exceeded

        self.agent_costs: dict[str, float] = {}
        self.global_cost: float = 0.0
        self._warned_agents: set[str] = set()
        self._cost_history: list[dict[str, Any]] = []

    def record_cost(self, agent_name: str, cost: float, ticket_id: str | None = None) -> None:
        """Record a cost and check budget limits.

        Args:
            agent_name: Name of the agent incurring the cost
            cost: Cost in USD
            ticket_id: Optional ticket/task identifier for tracking

        Raises:
            BudgetExceededException: If agent budget exceeded
            GlobalBudgetExceededException: If global budget exceeded
        """
        # Update tracking
        self.agent_costs[agent_name] = self.agent_costs.get(agent_name, 0.0) + cost
        self.global_cost += cost

        # Record history
        self._cost_history.append(
            {
                "timestamp": datetime.now(UTC).isoformat(),
                "agent": agent_name,
                "cost": cost,
                "ticket_id": ticket_id,
                "cumulative_global": self.global_cost,
            }
        )

        agent_budget = self.config.get_agent_budget(agent_name)
        agent_spent = self.agent_costs[agent_name]

        # Check agent budget exceeded
        if agent_spent >= agent_budget:
            if self.on_exceeded:
                self.on_exceeded(agent_name, agent_spent, agent_budget)
            raise BudgetExceededException(agent_name, agent_spent, agent_budget)

        # Check agent budget warning
        if agent_spent >= agent_budget * self.config.warning_threshold:
            if agent_name not in self._warned_agents:
                self._warned_agents.add(agent_name)
                if self.on_warning:
                    self.on_warning(agent_name, agent_spent, agent_budget)

        # Check global budget exceeded
        if self.global_cost >= self.config.global_budget_usd:
            if self.on_exceeded:
                self.on_exceeded("GLOBAL", self.global_cost, self.config.global_budget_usd)
            raise GlobalBudgetExceededException(self.global_cost, self.config.global_budget_usd)

        # Check global budget warning
        if self.global_cost >= self.config.global_budget_usd * self.config.warning_threshold:
            if "GLOBAL" not in self._warned_agents:
                self._warned_agents.add("GLOBAL")
                if self.on_warning:
                    self.on_warning("GLOBAL", self.global_cost, self.config.global_budget_usd)

    def get_remaining_budget(self, agent_name: str) -> float:
        """Get remaining budget for an agent."""
        agent_budget = self.config.get_agent_budget(agent_name)
        agent_spent = self.agent_costs.get(agent_name, 0.0)
        return max(0, agent_budget - agent_spent)

    def get_global_remaining(self) -> float:
        """Get remaining global budget."""
        return max(0, self.config.global_budget_usd - self.global_cost)

    def can_spend(self, agent_name: str, estimated_cost: float) -> bool:
        """Check if an agent can afford an estimated cost."""
        return self.get_remaining_budget(agent_name) >= estimated_cost

    def get_report(self) -> dict[str, Any]:
        """Get comprehensive budget report."""
        return {
            "global": {
                "spent": self.global_cost,
                "budget": self.config.global_budget_usd,
                "remaining": self.get_global_remaining(),
                "utilization": (
                    self.global_cost / self.config.global_budget_usd
                    if self.config.global_budget_usd > 0
                    else 0
                ),
            },
            "by_agent": {
                agent: {
                    "spent": spent,
                    "budget": self.config.get_agent_budget(agent),
                    "remaining": self.get_remaining_budget(agent),
                    "utilization": (
                        spent / self.config.get_agent_budget(agent)
                        if self.config.get_agent_budget(agent) > 0
                        else 0
                    ),
                }
                for agent, spent in self.agent_costs.items()
            },
            "warnings_issued": list(self._warned_agents),
            "transaction_count": len(self._cost_history),
        }

    def get_history(self) -> list[dict[str, Any]]:
        """Get full cost history."""
        return list(self._cost_history)

    def reset(self) -> None:
        """Reset all tracking (for testing or new sessions)."""
        self.agent_costs.clear()
        self.global_cost = 0.0
        self._warned_agents.clear()
        self._cost_history.clear()
