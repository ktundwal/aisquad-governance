"""Squad Governance - Semantic governance for AI agents.

This package provides runtime enforcement for AI agent systems,
focusing on semantic guardrails that containers can't handle natively.

Components:
- BudgetMonitor: Track and enforce API spending limits
- RateLimiter: Prevent API abuse with request limits
- CircuitBreaker: Handle cascading failures gracefully
- TimeBox: Enforce time limits per ticket/stage/session
- LoopDetector: Detect infinite loop patterns
- KillSwitch: Emergency stop with graceful shutdown
- AuditLog: Immutable action logging
- AgentPolicy: Declarative policy definitions
- PolicyEnforcer: Central enforcement point

Usage:
    from squad_governance import PolicyEnforcer, AgentPolicy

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
"""

from .agent_policy import (
    DEFAULT_POLICIES,
    AgentPolicy,
    FilesystemPolicy,
    NetworkPolicy,
    get_policy,
    load_policies_from_directory,
)
from .audit_log import AuditEntry, AuditLog
from .budget_monitor import (
    BudgetConfig,
    BudgetExceededException,
    BudgetMonitor,
    GlobalBudgetExceededException,
)
from .circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerOpenException,
    CircuitState,
    CircuitStats,
)
from .kill_switch import KillSwitch, KillSwitchActivatedException, KillSwitchEvent
from .loop_detector import LoopDetectedException, LoopDetector
from .policy_enforcer import PolicyDecision, PolicyEnforcer, PolicyResult
from .rate_limiter import RateLimitConfig, RateLimiter, RateLimitExceededException
from .time_box import TimeBox, TimeBoxConfig, TimeBoxExceededException

__version__ = "0.1.0"
__all__ = [
    # Budget
    "BudgetConfig",
    "BudgetMonitor",
    "BudgetExceededException",
    "GlobalBudgetExceededException",
    # Rate limiting
    "RateLimitConfig",
    "RateLimiter",
    "RateLimitExceededException",
    # Circuit breaker
    "CircuitBreaker",
    "CircuitBreakerOpenException",
    "CircuitState",
    "CircuitStats",
    # Time boxing
    "TimeBox",
    "TimeBoxConfig",
    "TimeBoxExceededException",
    # Loop detection
    "LoopDetector",
    "LoopDetectedException",
    # Kill switch
    "KillSwitch",
    "KillSwitchActivatedException",
    "KillSwitchEvent",
    # Audit
    "AuditLog",
    "AuditEntry",
    # Policy
    "AgentPolicy",
    "FilesystemPolicy",
    "NetworkPolicy",
    "get_policy",
    "load_policies_from_directory",
    "DEFAULT_POLICIES",
    # Enforcement
    "PolicyEnforcer",
    "PolicyDecision",
    "PolicyResult",
]
