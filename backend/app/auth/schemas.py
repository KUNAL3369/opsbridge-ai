"""Pydantic v2 request and response schemas for OPS-009A authentication & workspaces."""

from datetime import datetime
import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.auth import WorkspaceRole

_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_email(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("email must be a string")
    cleaned = value.strip().lower()
    if len(cleaned) > 254 or not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("email must be a valid email address")
    return cleaned


def validate_workspace_slug(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("slug must be a string")
    cleaned = value.strip().lower()
    if len(cleaned) < 2 or len(cleaned) > 80 or not _SLUG_PATTERN.match(cleaned):
        raise ValueError(
            "slug must be 2..80 lowercase alphanumeric characters separated by single hyphens"
        )
    return cleaned


class LoginRequest(BaseModel):
    """Credentials payload for session login."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=256)

    @field_validator("email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return normalize_email(value)


class WorkspaceSwitchRequest(BaseModel):
    """Payload to switch the active workspace bound to the current session."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID


class WorkspaceCreateRequest(BaseModel):
    """Payload for an authenticated user creating a workspace (becomes initial Owner)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=80)

    @field_validator("name", mode="before")
    @classmethod
    def check_name(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("name must be a string")
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("name must be at least 2 characters")
        return cleaned

    @field_validator("slug", mode="before")
    @classmethod
    def check_slug(cls, value: object) -> str | None:
        if value is None:
            return None
        return validate_workspace_slug(value)


class ChangePasswordRequest(BaseModel):
    """Payload to update the authenticated user's password and rotate sessions."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=256)


class UserSummary(BaseModel):
    """Safe public representation of an authenticated user (never exposes hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    display_name: str
    is_active: bool
    last_login_at: datetime | None = None


class WorkspaceMembershipSummary(BaseModel):
    """Workspace membership and assigned RBAC role for the authenticated user."""

    workspace_id: uuid.UUID
    workspace_slug: str
    workspace_name: str
    role: WorkspaceRole
    is_default: bool


class AuthSessionResponse(BaseModel):
    """Authenticated session summary including active workspace and memberships."""

    user: UserSummary
    active_workspace_id: uuid.UUID | None = None
    active_workspace: WorkspaceMembershipSummary | None = None
    workspaces: list[WorkspaceMembershipSummary] = Field(default_factory=list)


class LogoutResponse(BaseModel):
    """Confirmation payload after revoking the current server-side session."""

    logged_out: bool = True


class PasswordChangeResponse(BaseModel):
    """Confirmation payload after password change and session rotation."""

    password_updated: bool = True
    sessions_rotated: bool = True


class WorkspaceCurrentResponse(BaseModel):
    """Active workspace details, caller role, and server-derived permission set."""

    workspace_id: uuid.UUID
    workspace_slug: str
    workspace_name: str
    is_active: bool
    role: WorkspaceRole
    is_default: bool
    permissions: list[str]


class WorkspaceUpdateRequest(BaseModel):
    """Payload to update active workspace metadata (Owner only)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=80)

    @field_validator("name", mode="before")
    @classmethod
    def check_name(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("name must be a string")
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("name must be at least 2 characters")
        return cleaned

    @field_validator("slug", mode="before")
    @classmethod
    def check_slug(cls, value: object) -> str | None:
        if value is None:
            return None
        return validate_workspace_slug(value)

    @model_validator(mode="after")
    def validate_non_empty_patch(self) -> "WorkspaceUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one updatable field must be provided")
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class WorkspaceMemberResponse(BaseModel):
    """Workspace membership entry joined with safe user identity metadata."""

    user_id: uuid.UUID
    email: str
    display_name: str
    is_active: bool
    role: WorkspaceRole
    is_default: bool
    joined_at: datetime


class WorkspaceMemberListResponse(BaseModel):
    """Pageless list of workspace members ordered by role and join time."""

    items: list[WorkspaceMemberResponse]
    total: int


class WorkspaceMemberRoleUpdateRequest(BaseModel):
    """Payload to update an existing member's RBAC role inside the active workspace."""

    model_config = ConfigDict(extra="forbid")

    role: WorkspaceRole


class WorkspaceTransferOwnershipRequest(BaseModel):
    """Payload to transfer workspace Owner role to another active member."""

    model_config = ConfigDict(extra="forbid")

    target_user_id: uuid.UUID


class WorkspaceInvitationCreateRequest(BaseModel):
    """Payload to generate a controlled workspace invitation token (no email infra)."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=254)
    role: WorkspaceRole = WorkspaceRole.MEMBER
    expires_in_hours: int = Field(default=72, ge=1, le=720)

    @field_validator("email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return normalize_email(value)


class WorkspaceInvitationResponse(BaseModel):
    """Serialized invitation metadata (never exposes hashed token)."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    email: str
    role: WorkspaceRole
    invited_by_user_id: uuid.UUID
    expires_at: datetime
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None
    status: str
    delivery_status: str = "disabled"
    delivery_provider: str = "disabled"
    delivery_failure_category: str | None = None
    created_at: datetime


class WorkspaceInvitationCreatedResponse(WorkspaceInvitationResponse):
    """One-time creation response containing plaintext invite token for manual delivery."""

    invitation_token: str
    delivery_note: str


class NotificationPreferenceResponse(BaseModel):
    """Workspace-scoped email/operational notification preferences for the active user."""

    workspace_id: uuid.UUID
    user_id: uuid.UUID
    email_enabled: bool
    approval_events_enabled: bool
    execution_events_enabled: bool


class NotificationPreferenceUpdateRequest(BaseModel):
    """Update workspace-scoped notification preferences for the active user."""

    model_config = ConfigDict(extra="forbid")

    email_enabled: bool | None = None
    approval_events_enabled: bool | None = None
    execution_events_enabled: bool | None = None


class WorkspaceIntegrationPolicyResponse(BaseModel):
    """Workspace-scoped external tool policy (never exposes global credentials)."""

    workspace_id: uuid.UUID
    external_email_enabled: bool
    allowed_email_domains: list[str]
    allowed_email_recipients: list[str]
    daily_email_limit: int
    server_email_provider: str
    server_external_email_enabled: bool
    external_whatsapp_enabled: bool = False
    allowed_whatsapp_phones: list[str] = Field(default_factory=list)
    daily_whatsapp_limit: int = 25
    server_whatsapp_provider: str = "disabled"
    server_external_whatsapp_enabled: bool = False


class WorkspaceIntegrationPolicyUpdateRequest(BaseModel):
    """Owner-only update payload for workspace external tool allowlists and enablement."""

    model_config = ConfigDict(extra="forbid")

    external_email_enabled: bool | None = None
    allowed_email_domains: list[str] | None = Field(default=None, max_length=50)
    allowed_email_recipients: list[str] | None = Field(default=None, max_length=100)
    daily_email_limit: int | None = Field(default=None, ge=1, le=1000)
    external_whatsapp_enabled: bool | None = None
    allowed_whatsapp_phones: list[str] | None = Field(default=None, max_length=50)
    daily_whatsapp_limit: int | None = Field(default=None, ge=1, le=1000)

    @field_validator("allowed_whatsapp_phones", mode="before")
    @classmethod
    def check_whatsapp_phones(cls, value: object) -> list[str] | None:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("allowed_whatsapp_phones must be a list of phone strings")
        cleaned: list[str] = []
        for raw in value:
            if not isinstance(raw, str):
                raise ValueError("phone entry must be a string")
            digits = "".join(ch for ch in raw.strip() if ch.isdigit())
            if len(digits) < 7 or len(digits) > 15:
                raise ValueError(f"Invalid E.164 phone allowlist entry '{raw}'")
            if digits not in cleaned:
                cleaned.append(digits)
        return cleaned

    @field_validator("allowed_email_domains", mode="before")
    @classmethod
    def check_domains(cls, value: object) -> list[str] | None:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("allowed_email_domains must be a list of domain names")
        cleaned: list[str] = []
        for raw in value:
            if not isinstance(raw, str):
                raise ValueError("domain must be a string")
            dom = raw.strip().lower().lstrip("@")
            if not dom or "." not in dom or any(ch.isspace() for ch in dom) or "*" in dom:
                raise ValueError(f"Invalid email domain allowlist entry '{raw}'")
            if dom not in cleaned:
                cleaned.append(dom)
        return cleaned

    @field_validator("allowed_email_recipients", mode="before")
    @classmethod
    def check_recipients(cls, value: object) -> list[str] | None:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("allowed_email_recipients must be a list of emails")
        cleaned: list[str] = []
        for raw in value:
            norm = normalize_email(raw)
            if norm not in cleaned:
                cleaned.append(norm)
        return cleaned


class ForgotPasswordRequest(BaseModel):
    """Self-service password recovery initiation request."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def check_email(cls, value: object) -> str:
        return normalize_email(value)


class ForgotPasswordResponse(BaseModel):
    """Generic account-enumeration-resistant password recovery response."""

    accepted: bool = True
    message: str


class ResetPasswordRequest(BaseModel):
    """Complete password reset using a single-use recovery token."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=256)

    @field_validator("token", mode="before")
    @classmethod
    def check_token(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("token must be a string")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("token must not be empty")
        return cleaned


class ResetPasswordResponse(BaseModel):
    """Confirmation that password reset succeeded and all prior sessions were revoked."""

    password_reset: bool = True
    sessions_revoked: bool = True


class PhoneOtpEnrollRequest(BaseModel):
    """Authenticated request to enroll/change a phone number (requires current password)."""

    model_config = ConfigDict(extra="forbid")

    phone_e164: str = Field(..., min_length=7, max_length=24)
    current_password: str = Field(..., min_length=1, max_length=256)


class PhoneOtpChallengeResponse(BaseModel):
    """Sanitized metadata for an issued phone verification OTP challenge."""

    challenge_id: uuid.UUID
    destination_masked: str
    expires_at: datetime
    delivery_status: str


class PhoneOtpVerifyRequest(BaseModel):
    """Verify phone enrollment ownership using submitted numeric OTP."""

    model_config = ConfigDict(extra="forbid")

    challenge_id: uuid.UUID
    phone_e164: str = Field(..., min_length=7, max_length=24)
    otp_code: str = Field(..., min_length=6, max_length=8)


class PhoneOtpVerifyResponse(BaseModel):
    """Result after verifying enrolled user phone ownership."""

    phone_verified: bool = True
    phone_masked: str


class WorkspaceInvitationListResponse(BaseModel):
    """List of workspace invitations ordered newest-first."""

    items: list[WorkspaceInvitationResponse]
    total: int


class AcceptInvitationRequest(BaseModel):
    """Payload to redeem a controlled workspace invitation token."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=16, max_length=256)
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    password: str | None = Field(default=None, min_length=8, max_length=256)

    @field_validator("token", mode="before")
    @classmethod
    def check_token(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("token must be a string")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("token must not be empty")
        return cleaned

    @field_validator("display_name", mode="before")
    @classmethod
    def check_display_name(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("display_name must be a string")
        cleaned = value.strip()
        return cleaned or None
