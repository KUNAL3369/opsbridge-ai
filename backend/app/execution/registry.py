from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.execution.tools import (
    CheckUserAccessInput,
    CheckUserAccessOutput,
    ExecutionContext,
    ProvisionTestAccessInput,
    ProvisionTestAccessOutput,
    ResetTestPasswordInput,
    ResetTestPasswordOutput,
    run_check_user_access,
    run_provision_test_access,
    run_reset_test_password,
)
from app.models.execution import ToolRiskLevel


@dataclass(frozen=True)
class ToolDefinition:
    """Static metadata and typed handler binding for an allowlisted tool."""

    name: str
    description: str
    version: str
    risk: ToolRiskLevel
    requires_approval: bool
    enabled: bool
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    handler: Callable[[Any, ExecutionContext], BaseModel]

    def __post_init__(self) -> None:
        expected_requires_approval = self.risk == ToolRiskLevel.SIMULATED_WRITE
        if self.requires_approval != expected_requires_approval:
            raise ValueError(
                f"Tool '{self.name}' requires_approval invariant violated for risk '{self.risk.value}'."
            )


TOOL_REGISTRY: dict[str, ToolDefinition] = {
    "check_user_access": ToolDefinition(
        name="check_user_access",
        description=(
            "Simulated read-only check verifying whether a user has access to an internal resource."
        ),
        version="1.0.0",
        risk=ToolRiskLevel.READ_ONLY,
        requires_approval=False,
        enabled=True,
        input_model=CheckUserAccessInput,
        output_model=CheckUserAccessOutput,
        handler=run_check_user_access,
    ),
    "provision_test_access": ToolDefinition(
        name="provision_test_access",
        description=(
            "Simulated write operation modeling least-privilege access provisioning after human approval."
        ),
        version="1.0.0",
        risk=ToolRiskLevel.SIMULATED_WRITE,
        requires_approval=True,
        enabled=True,
        input_model=ProvisionTestAccessInput,
        output_model=ProvisionTestAccessOutput,
        handler=run_provision_test_access,
    ),
    "reset_test_password": ToolDefinition(
        name="reset_test_password",
        description=(
            "Simulated write operation modeling a password-reset workflow step without generating real credentials."
        ),
        version="1.0.0",
        risk=ToolRiskLevel.SIMULATED_WRITE,
        requires_approval=True,
        enabled=True,
        input_model=ResetTestPasswordInput,
        output_model=ResetTestPasswordOutput,
        handler=run_reset_test_password,
    ),
}


def list_registered_tools() -> list[ToolDefinition]:
    """Return registered tools in deterministic sorted order."""
    return [TOOL_REGISTRY[name] for name in sorted(TOOL_REGISTRY)]


def get_registered_tool(tool_name: str) -> ToolDefinition | None:
    """Look up a registered tool strictly by exact allowlisted name."""
    return TOOL_REGISTRY.get(tool_name)
