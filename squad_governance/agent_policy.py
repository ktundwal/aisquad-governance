"""Agent policy definitions for governance."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Optional YAML support
try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False


@dataclass
class FilesystemPolicy:
    """Filesystem access policy for containers.

    Used to configure container volume mounts.

    Attributes:
        read_paths: Glob patterns for read access
        write_paths: Glob patterns for write access
        deny_paths: Glob patterns to explicitly deny
    """

    read_paths: list[str] = field(default_factory=lambda: ["**/*"])
    write_paths: list[str] = field(default_factory=list)
    deny_paths: list[str] = field(default_factory=lambda: [".env", "**/.env", "**/secrets/**"])


@dataclass
class NetworkPolicy:
    """Network access policy for containers.

    Used to configure container network rules.

    Attributes:
        allow_network: Whether to allow network access
        allowed_hosts: Specific hosts to allow (if allow_network)
        allowed_ports: Specific ports to allow
    """

    allow_network: bool = False
    allowed_hosts: list[str] = field(default_factory=list)
    allowed_ports: list[int] = field(default_factory=list)


@dataclass
class AgentPolicy:
    """Complete policy definition for an agent.

    Declares what an agent needs and what limits apply.
    Used by both squad-governance (enforcement) and container
    orchestration (configuration).

    Attributes:
        agent_name: Name of the agent
        description: Human-readable description

        # Cost governance (enforced by squad-governance)
        max_cost_usd: Maximum spending allowed
        max_tokens_per_request: Max tokens per API call
        max_requests_per_minute: Rate limit

        # Time governance
        max_task_duration_seconds: Max time per task
        max_stage_duration_seconds: Max time per stage

        # Behavioral governance
        max_retries_per_action: Max retries before circuit break
        circuit_breaker_threshold: Failures before opening circuit
        max_stage_visits: Loop detection threshold

        # Container config (used by orchestrator)
        filesystem: Filesystem access policy
        network: Network access policy
        tools: Allowed tools/commands

        # Escalation
        escalation_contacts: Who to notify on issues
        auto_escalate_on: Conditions that trigger escalation
    """

    agent_name: str
    description: str = ""

    # Cost governance
    max_cost_usd: float = 10.0
    max_tokens_per_request: int = 100_000
    max_requests_per_minute: int = 30

    # Time governance
    max_task_duration_seconds: float = 1800.0  # 30 min
    max_stage_duration_seconds: float = 600.0  # 10 min

    # Behavioral governance
    max_retries_per_action: int = 3
    circuit_breaker_threshold: int = 5
    max_stage_visits: int = 3

    # Container config
    filesystem: FilesystemPolicy = field(default_factory=FilesystemPolicy)
    network: NetworkPolicy = field(default_factory=NetworkPolicy)
    tools: list[str] = field(default_factory=list)

    # Escalation
    escalation_contacts: list[str] = field(default_factory=lambda: ["human_reviewer"])
    auto_escalate_on: list[str] = field(default_factory=lambda: ["budget_warning", "loop_detected"])

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentPolicy":
        """Create policy from dictionary.

        Args:
            data: Policy configuration dictionary

        Returns:
            AgentPolicy instance
        """
        # Handle nested objects
        if "filesystem" in data and isinstance(data["filesystem"], dict):
            data["filesystem"] = FilesystemPolicy(**data["filesystem"])
        if "network" in data and isinstance(data["network"], dict):
            data["network"] = NetworkPolicy(**data["network"])

        return cls(**data)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "AgentPolicy":
        """Load policy from YAML file.

        Args:
            path: Path to YAML file

        Returns:
            AgentPolicy instance

        Raises:
            ImportError: If PyYAML not installed
        """
        if not HAS_YAML:
            raise ImportError("PyYAML required: pip install squad-governance[yaml]")

        with open(path) as f:
            data = yaml.safe_load(f)

        return cls.from_dict(data)

    def to_dict(self) -> dict[str, Any]:
        """Convert policy to dictionary.

        Returns:
            Policy as dictionary
        """
        return {
            "agent_name": self.agent_name,
            "description": self.description,
            "max_cost_usd": self.max_cost_usd,
            "max_tokens_per_request": self.max_tokens_per_request,
            "max_requests_per_minute": self.max_requests_per_minute,
            "max_task_duration_seconds": self.max_task_duration_seconds,
            "max_stage_duration_seconds": self.max_stage_duration_seconds,
            "max_retries_per_action": self.max_retries_per_action,
            "circuit_breaker_threshold": self.circuit_breaker_threshold,
            "max_stage_visits": self.max_stage_visits,
            "filesystem": {
                "read_paths": self.filesystem.read_paths,
                "write_paths": self.filesystem.write_paths,
                "deny_paths": self.filesystem.deny_paths,
            },
            "network": {
                "allow_network": self.network.allow_network,
                "allowed_hosts": self.network.allowed_hosts,
                "allowed_ports": self.network.allowed_ports,
            },
            "tools": self.tools,
            "escalation_contacts": self.escalation_contacts,
            "auto_escalate_on": self.auto_escalate_on,
        }


# Pre-defined policies for common agent types
DEFAULT_POLICIES: dict[str, AgentPolicy] = {
    "architect": AgentPolicy(
        agent_name="architect",
        description="Designs system architecture and technical specifications",
        max_cost_usd=20.0,
        max_task_duration_seconds=1200.0,  # 20 min
        tools=["Read", "Glob", "Grep"],  # Read-only
        filesystem=FilesystemPolicy(
            read_paths=["**/*"],
            write_paths=["docs/design/**", "docs/architecture/**"],
        ),
        network=NetworkPolicy(allow_network=False),
    ),
    "senior_dev": AgentPolicy(
        agent_name="senior_dev",
        description="Implements code to make tests pass (TDD green phase)",
        max_cost_usd=30.0,
        max_task_duration_seconds=2400.0,  # 40 min
        max_retries_per_action=5,  # TDD needs more attempts
        tools=["Read", "Write", "Edit", "Bash(pytest*)", "Bash(python*)"],
        filesystem=FilesystemPolicy(
            read_paths=["**/*"],
            write_paths=["src/**", "tests/**", "lib/**"],
        ),
        network=NetworkPolicy(
            allow_network=True,
            allowed_hosts=["pypi.org", "files.pythonhosted.org"],
        ),
    ),
    "dev": AgentPolicy(
        agent_name="dev",
        description="Writes failing tests first (TDD red phase)",
        max_cost_usd=5.0,  # Haiku is cheap
        max_task_duration_seconds=900.0,  # 15 min
        tools=["Read", "Write", "Edit"],
        filesystem=FilesystemPolicy(
            read_paths=["**/*"],
            write_paths=["tests/**"],
        ),
        network=NetworkPolicy(allow_network=False),
    ),
    "bouncer": AgentPolicy(
        agent_name="bouncer",
        description="Quality gates - design, code, and pre-prod review",
        max_cost_usd=25.0,  # Reviews all tickets
        max_task_duration_seconds=600.0,  # 10 min per review
        tools=["Read", "Glob", "Grep"],  # Read-only
        filesystem=FilesystemPolicy(
            read_paths=["**/*"],
            write_paths=[],  # No writes allowed
        ),
        network=NetworkPolicy(allow_network=False),
    ),
    "product_owner": AgentPolicy(
        agent_name="product_owner",
        description="Clarifies requirements and decomposes missions into tickets",
        max_cost_usd=15.0,
        max_task_duration_seconds=1800.0,  # 30 min
        tools=["Read", "Glob"],
        filesystem=FilesystemPolicy(
            read_paths=["**/*"],
            write_paths=["docs/requirements/**", "docs/tickets/**"],
        ),
        network=NetworkPolicy(allow_network=False),
    ),
    "on_call": AgentPolicy(
        agent_name="on_call",
        description="Validates operational readiness (5-min detect, 25-min resolve)",
        max_cost_usd=15.0,
        max_task_duration_seconds=1200.0,  # 20 min
        tools=["Read", "Glob", "Grep", "Bash(docker*)", "Bash(kubectl*)"],
        filesystem=FilesystemPolicy(
            read_paths=["**/*"],
            write_paths=["docs/runbooks/**", "monitoring/**"],
        ),
        network=NetworkPolicy(
            allow_network=True,
            allowed_hosts=["localhost", "127.0.0.1"],
            allowed_ports=[9090, 3000],  # Prometheus, Grafana
        ),
    ),
}


def get_policy(agent_name: str) -> AgentPolicy:
    """Get policy for an agent.

    Args:
        agent_name: Name of the agent

    Returns:
        AgentPolicy (default if not found)
    """
    return DEFAULT_POLICIES.get(agent_name, AgentPolicy(agent_name=agent_name))


def load_policies_from_directory(path: str | Path) -> dict[str, AgentPolicy]:
    """Load all policies from a directory.

    Expects YAML files named {agent_name}.yaml

    Args:
        path: Directory containing policy YAML files

    Returns:
        Dictionary of agent_name -> AgentPolicy
    """
    if not HAS_YAML:
        raise ImportError("PyYAML required: pip install squad-governance[yaml]")

    path = Path(path)
    policies = {}

    for yaml_file in path.glob("*.yaml"):
        policy = AgentPolicy.from_yaml(yaml_file)
        policies[policy.agent_name] = policy

    return policies
