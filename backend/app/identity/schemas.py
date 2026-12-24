from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.core.security import MAX_PASSWORD, MIN_PASSWORD

from .access import RoleName


def _printable(value: str) -> str:
    if not value.isprintable():
        raise ValueError("contains characters that cannot be shown")
    return value


Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(_printable)
]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^\s@<>\"]+@[^\s@<>\"]+\.[^\s@<>\".]+$")
]
NewPassword = Annotated[str, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD)]
Password = Annotated[str, Field(min_length=1, max_length=MAX_PASSWORD)]
Token = Annotated[str, Field(min_length=20, max_length=200)]
InvitedRole = Literal["admin", "editor", "viewer"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignUp(Input):
    name: Name
    email: Email
    password: NewPassword
    organization: Name


class SignIn(Input):
    email: Email
    password: Password


class OrganizationOut(BaseModel):
    id: UUID
    name: str
    role: RoleName


class Me(BaseModel):
    id: UUID
    name: str
    email: str
    organizations: list[OrganizationOut]


class Rename(Input):
    name: Name


class ChangePassword(Input):
    current: Password
    new: NewPassword


class SessionOut(BaseModel):
    id: UUID
    current: bool
    user_agent: str | None
    last_seen_at: datetime


class MemberOut(BaseModel):
    user_id: UUID
    name: str
    email: str
    role: RoleName


class ChangeRole(Input):
    role: RoleName


class Invite(Input):
    email: Email
    role: InvitedRole


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: InvitedRole
    expires_at: datetime


class InvitationCreated(InvitationOut):
    token: str = Field(description="Shown once. Only its hash is stored.")


class InvitationToken(Input):
    token: Token


class InvitationPreview(BaseModel):
    organization: str
    email: str
    role: InvitedRole
    has_account: bool


class JoinAsNew(InvitationToken):
    name: Name
    password: NewPassword


class Joined(BaseModel):
    organization_id: UUID


class TeamOut(BaseModel):
    id: UUID
    name: str
    member_ids: list[UUID]


class CreateKey(Input):
    name: Name
    access: Literal["read", "write"]


class KeyOut(BaseModel):
    id: UUID
    name: str
    prefix: str
    access: Literal["read", "write"]
    owner: str
    last_used_at: datetime | None


class KeyCreated(KeyOut):
    key: str = Field(description="Shown once. Only its hash is stored.")


class AuditEntry(BaseModel):
    id: int
    action: str
    actor: str | None
    detail: dict[str, str]
    created_at: datetime


class AuditPage(BaseModel):
    entries: list[AuditEntry]
    next_before: int | None
