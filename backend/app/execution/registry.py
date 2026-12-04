from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.execution.tools import (
    CheckUserAccessInput,
    CheckUserAccessOutput,
    CheckWhatsAppDeviceHealthInput,
    CheckWhatsAppDeviceHealthOutput,
    ExecutionContext,
    ProvisionTestAccessInput,
    ProvisionTestAccessOutput,
    ResetTestPasswordInput,
    ResetTestPasswordOutput,
    SendOpsEmailInput,
    SendOpsEmailOutput,
    SendWhatsAppOpsAlertInput,
    SendWhatsAppOpsAlertOutput,
    run_check_user_access,
    run_check_whatsapp_device_health,
    run_provision_test_access,
    run_reset_test_password,
    run_send_ops_email,
    run_send_whatsapp_ops_alert,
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
        expected_requires_approval = self.risk in {
            ToolRiskLevel.SIMULATED_WRITE,
            ToolRiskLevel.EXTERNAL_WRITE,
        }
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
    "send_ops_email": ToolDefinition(
        name="send_ops_email",
        description=(
            "Controlled external write operation sending a plain-text operational email to an allowlisted recipient after exact-argument human approval."
        ),
        version="1.0.0",
        risk=ToolRiskLevel.EXTERNAL_WRITE,
        requires_approval=True,
        enabled=True,
        input_model=SendOpsEmailInput,
        output_model=SendOpsEmailOutput,
        handler=run_send_ops_email,
    ),
    "send_whatsapp_ops_alert": ToolDefinition(
        name="send_whatsapp_ops_alert",
        description=(
            "Optional external write operation sending a WhatsApp operational alert via GoWA to an allowlisted phone after exact-argument human approval."
        ),
        version="1.0.0",
        risk=ToolRiskLevel.EXTERNAL_WRITE,
        requires_approval=True,
        enabled=True,
        input_model=SendWhatsAppOpsAlertInput,
        output_model=SendWhatsAppOpsAlertOutput,
        handler=run_send_whatsapp_ops_alert,
    ),
    "check_whatsapp_device_health": ToolDefinition(
        name="check_whatsapp_device_health",
        description=(
            "Read-only connectivity check for the optional server-configured GoWA WhatsApp device (never exposes QR codes or credentials)."
        ),
        version="1.0.0",
        risk=ToolRiskLevel.READ_ONLY,
        requires_approval=False,
        enabled=True,
        input_model=CheckWhatsAppDeviceHealthInput,
        output_model=CheckWhatsAppDeviceHealthOutput,
        handler=run_check_whatsapp_device_health,
    ),
}


def list_registered_tools() -> list[ToolDefinition]:
    """Return registered tools in deterministic sorted order."""
    return [TOOL_REGISTRY[name] for name in sorted(TOOL_REGISTRY)]


def get_registered_tool(tool_name: str) -> ToolDefinition | None:
    """Look up a registered tool strictly by exact allowlisted name."""
    return TOOL_REGISTRY.get(tool_name)
