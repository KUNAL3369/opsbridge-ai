"""Pydantic v2 request and response schemas for OPS-009A authentication & workspaces."""

from datetime import datetime
import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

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
