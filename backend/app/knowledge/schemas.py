from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from app.identity.schemas import Input, Name

Level = Literal["read", "write", "manage"]
TagName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[^,\x00-\x1f]+$")
]
Status = Literal["queued", "parsing", "chunking", "embedding", "ready", "failed"]
Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00-\x1f\x7f]+$")
]


class BaseOut(BaseModel):
    id: UUID
    name: str
    description: str
    level: Level | None = Field(description="Null for an administrator who manages access but may not read.")
    can_write: bool
    documents: int


class CreateBase(Input):
    name: Name
    description: Annotated[str, Field(max_length=500)] = ""
    everyone: bool = Field(True, description="Give the whole organization access. Editors may then add documents.")


class ChangeBase(Input):
    name: Name | None = None
    description: Annotated[str, Field(max_length=500)] | None = None


class Grant(Input):
    principal_id: UUID = Field(description="A person, a team, or the organization itself for everyone.")
    level: Level


class DocumentGrant(Input):
    principal_id: UUID
    level: Literal["read", "write"]


class SetGrants(Input):
    grants: Annotated[list[Grant], Field(max_length=200)]


class DocumentAccess(Input):
    restricted: bool
    grants: Annotated[list[DocumentGrant], Field(max_length=200, default_factory=list)]


class FolderOut(BaseModel):
    id: UUID
    parent_id: UUID | None
    name: str


class CreateFolder(Input):
    name: Name
    parent_id: UUID | None = None


class Warning(BaseModel):
    code: str
    pages: list[int] = []
    count: int = 0


class DocumentOut(BaseModel):
    id: UUID
    kb_id: UUID
    folder_id: UUID | None
    title: str
    file_type: str
    size: int
    status: Status = Field(
        description="Of the newest version. An older one stays searchable until the newest is ready."
    )
    error: str | None
    language: str | None
    warnings: list[Warning]
    version: int
    restricted: bool
    archived: bool
    can_write: bool
    tags: list[str]
    created_at: datetime


class DocumentPage(BaseModel):
    documents: list[DocumentOut]
    next_cursor: str | None


class ChangeDocument(Input):
    title: Title | None = None
    folder_id: UUID | None = None
    tags: Annotated[list[TagName], Field(max_length=20)] | None = None
    archived: bool | None = None


class VersionOut(BaseModel):
    id: UUID
    version: int
    file_name: str
    size: int
    status: Status
    error: str | None
    current: bool
    author: str | None
    created_at: datetime


class PassageOut(BaseModel):
    ordinal: int
    heading_path: list[str]
    page_from: int | None
    page_to: int | None
    content: str


class PassagePage(BaseModel):
    passages: list[PassageOut]
    next_after: int | None
