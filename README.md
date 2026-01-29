# Squad Governance

Semantic governance for AI agents: budgets, rate limits, circuit breakers, and audit logging.

## Overview

Squad Governance provides runtime enforcement for AI agent systems. It focuses on **semantic guardrails** that require understanding agent behavior - things containers can't do natively.

```
┌─────────────────────────────────────────────────────────────────┐
│                        Agent Policy                              │
│   (Declarative: what agent needs/can do)                        │
└─────────────────────────────────────────────────────────────────┘
                              │
          ┌───────────────────┴───────────────────┐
          ▼                                       ▼
┌─────────────────────┐                 ┌─────────────────────────┐
│   Container Layer   │                 │   squad-governance      │
│   (Physical)        │                 │   (Semantic)            │
├─────────────────────┤                 ├─────────────────────────┤
│ • Volume mounts     │                 │ • Budget enforcement    │
│ • Network policy    │                 │ • Loop detection        │
│ • CPU/memory limits │                 │ • Circuit breakers      │
│ • Process isolation │                 │ • Time boxing           │
│                     │                 │ • Anomaly detection     │
│                     │                 │ • Audit logging         │
└─────────────────────┘                 └─────────────────────────┘
```

## Components

### Cost & Resources
- **BudgetMonitor**: Track and enforce API spending limits per agent and globally
- **TokenMonitor**: Track context window consumption
- **RateLimiter**: Prevent API abuse with requests-per-minute limits

### Behavioral
- **LoopDetector**: Detect ping-pong patterns, excessive retries, stuck workflows
- **CircuitBreaker**: After N failures, stop + backoff + escalate
- **AnomalyDetector**: Spot unusual output sizes, action sequences

### Time
- **TimeBox**: Per-ticket, per-stage, per-session time limits
- **KillSwitch**: Emergency stop with graceful task cancellation

### Observability
- **AuditLog**: Immutable record of actions + rationale + decision chain
- **Checkpoint**: Semantic state snapshots for rollback

### Orchestration
- **AgentPolicy**: Declarative policy definitions (loads from squad-skills)
- **PolicyEnforcer**: Central enforcement point for all policies

## Installation

```bash
pip install squad-governance
```

Or with uv:

```bash
uv add squad-governance
```

## Quick Start

### Budget Monitoring

```python
from squad_governance import BudgetMonitor, BudgetConfig

config = BudgetConfig(
    global_budget_usd=100.0,
    warning_threshold=0.8,
    per_agent_budget_usd={"architect": 20.0, "senior_dev": 30.0}
)

monitor = BudgetMonitor(config)
monitor.record_cost("architect", 5.50, ticket_id="TASK-1")
print(f"Remaining: ${monitor.get_remaining_budget('architect'):.2f}")
```

### Circuit Breaker

```python
from squad_governance import CircuitBreaker

breaker = CircuitBreaker(
    failure_threshold=3,
    recovery_timeout=60.0,
    half_open_max_calls=1
)

async def call_api():
    async with breaker.protect("api_call"):
        return await risky_operation()
```

### Time Boxing

```python
from squad_governance import TimeBox

time_box = TimeBox(
    per_ticket_seconds=1800,    # 30 min per ticket
    per_stage_seconds={"design": 600, "development": 1200},
    session_seconds=14400       # 4 hours total
)

time_box.start_ticket("TASK-1")
time_box.start_stage("TASK-1", "design")
# ... work happens ...
time_box.check("TASK-1")  # Raises TimeBoxExceededException if over
```

### Audit Logging

```python
from squad_governance import AuditLog

audit = AuditLog(storage_path="./audit")

audit.record(
    agent="senior_dev",
    action="file_write",
    target="src/main.py",
    rationale="Implementing user authentication per ticket TASK-1",
    inputs={"lines_added": 45},
    outputs={"success": True}
)

# Query history
history = audit.get_agent_history("senior_dev", limit=10)
```

### Policy Enforcement

```python
from squad_governance import PolicyEnforcer, AgentPolicy

# Load policies from squad-skills governance skill
enforcer = PolicyEnforcer.from_skill("governance")

# Or define programmatically
policy = AgentPolicy(
    agent_name="senior_dev",
    max_cost_usd=15.0,
    max_task_duration_seconds=2400,
    max_retries_per_action=5,
    circuit_breaker_threshold=3
)

# Check before action
result = await enforcer.check_action(
    agent="senior_dev",
    action="bash_execute",
    context={"command": "pytest tests/"}
)

if result.allowed:
    # Proceed
elif result.escalate:
    # Human review needed
else:
    # Blocked by policy
```

## Integration with squad-skills

Policies can be defined as YAML in the `governance` skill:

```yaml
# squad-skills/skills/governance/policies/senior_dev.yaml
agent_name: senior_dev
max_cost_usd: 15.0
max_task_duration_seconds: 2400
max_retries_per_action: 5
circuit_breaker_threshold: 3
escalation_contacts:
  - human_reviewer
```

The governance skill also provides instructions that teach agents to be cost-conscious and handle limit warnings gracefully.

## Exceptions

| Exception | When Raised |
|-----------|-------------|
| `BudgetExceededException` | Agent budget exceeded |
| `GlobalBudgetExceededException` | Global budget exceeded |
| `RateLimitExceededException` | Too many requests |
| `CircuitBreakerOpenException` | Circuit breaker is open |
| `TimeBoxExceededException` | Time limit exceeded |
| `KillSwitchActivatedException` | Emergency stop active |
| `LoopDetectedException` | Infinite loop pattern detected |

## Philosophy

1. **Semantic over physical** - Focus on what containers can't do
2. **Fail fast** - Detect problems early, stop before damage
3. **Graceful degradation** - Warn before hard limits, escalate before blocking
4. **Observable** - Full audit trail for debugging and compliance
5. **Policy-driven** - Declare once in skills, enforce everywhere in code

## License

MIT
