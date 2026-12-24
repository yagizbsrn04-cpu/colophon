"""Reading, organizing and deleting documents. The database applies the same rules again."""

import base64
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.identity.access import Db, Member, Role, Viewer
from app.identity.audit import record
from app.ingestion.process import EXTENSION, KIND
from app.jobs.queue import enqueue

from .bases import known_principals, not_found
from .schemas import (
    ChangeDocument,
    DocumentAccess,
    DocumentGrant,
    DocumentOut,
    DocumentPage,
    PassageOut,
    PassagePage,
    VersionOut,
)
from .storage import LocalStorage, document_prefix

router = APIRouter(tags=["documents"])
_SELECT = """
SELECT d.id, d.kb_id, d.folder_id, d.title, d.restricted, d.archived_at IS NOT NULL AS archived, d.created_at,
       app.may_write_document(d.id, d.kb_id, d.restricted, d.created_by, d.read_principals) AS can_write,
       v.version, v.mime_type, v.byte_size AS size, v.status, v.error, v.language, v.warnings,
       ARRAY(SELECT t.name::text FROM document_tags dt JOIN tags t ON t.id = dt.tag_id WHERE dt.document_id = d.id ORDER BY lower(t.name::text)) AS tags
FROM documents d JOIN LATERAL (SELECT * FROM document_versions x WHERE x.document_id = d.id ORDER BY x.version DESC LIMIT 1) v ON true"""


def _out(row: object) -> DocumentOut:
    values = dict(row._mapping)  # type: ignore[attr-defined]
    return DocumentOut(file_type=EXTENSION[values.pop("mime_type")], **values)


async def load_document(c: AsyncConnection, document_id: UUID) -> DocumentOut:
    row = (await c.execute(text(_SELECT + " WHERE d.id = :d"), {"d": document_id})).first()
    if row is None:
        raise not_found()
    return _out(row)


async def _writable(c: AsyncConnection, document_id: UUID) -> DocumentOut:
    document = await load_document(c, document_id)
    if not document.can_write:
        raise AppError(403, "forbidden", "You can only read this document.")
    return document


def _cursor(created: datetime, document_id: UUID) -> str:
    return base64.urlsafe_b64encode(f"{created.isoformat()}|{document_id}".encode()).decode()


def _read_cursor(value: str) -> tuple[datetime, UUID]:
    try:
        created, _, document_id = base64.urlsafe_b64decode(value.encode()).decode().partition("|")
        return datetime.fromisoformat(created), UUID(document_id)
    except ValueError:
        raise AppError(422, "invalid_input", "The cursor is not valid.") from None


@router.get("/orgs/{org_id}/documents")
async def documents(
    access: Viewer,
    db: Db,
    kb_id: UUID | None = None,
    folder_id: UUID | None = None,
    root_only: bool = False,
    q: Annotated[str, Query(max_length=200)] = "",
    status: Literal["ready", "processing", "failed"] | None = None,
    tag: Annotated[str, Query(max_length=40)] = "",
    archived: bool = False,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> DocumentPage:
    after = _read_cursor(cursor) if cursor else (None, None)
    pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    async with db.tenant(access.context) as c:
        rows = (
            await c.execute(
                text(  # both parts are constants
                    _SELECT  # noqa: S608
                    + """ WHERE (d.archived_at IS NOT NULL) = :archived
                      AND (CAST(:kb AS uuid) IS NULL OR d.kb_id = :kb) AND (CAST(:folder AS uuid) IS NULL OR d.folder_id = :folder)
                      AND (NOT :root OR d.folder_id IS NULL) AND d.title ILIKE :pattern
                      AND (CAST(:status AS text) IS NULL OR (CASE WHEN v.status IN ('ready', 'failed') THEN v.status ELSE 'processing' END) = :status)
                      AND (:tag = '' OR EXISTS (SELECT 1 FROM document_tags dt JOIN tags t ON t.id = dt.tag_id WHERE dt.document_id = d.id AND t.name = CAST(:tag AS citext)))
                      AND (CAST(:after AS timestamptz) IS NULL OR (d.created_at, d.id) < (:after, CAST(:after_id AS uuid)))
                      ORDER BY d.created_at DESC, d.id DESC LIMIT :n"""
                ),
                {
                    "archived": archived,
                    "kb": kb_id,
                    "folder": folder_id,
                    "root": root_only,
                    "pattern": pattern,
                    "status": status,
                    "tag": tag,
                    "after": after[0],
                    "after_id": after[1],
                    "n": limit + 1,
                },
            )
        ).all()
    found = [_out(r) for r in rows[:limit]]
    return DocumentPage(
        documents=found, next_cursor=_cursor(found[-1].created_at, found[-1].id) if len(rows) > limit else None
    )


@router.get("/orgs/{org_id}/documents/{document_id}")
async def document(document_id: UUID, access: Viewer, db: Db) -> DocumentOut:
    async with db.tenant(access.context) as c:
        return await load_document(c, document_id)


@router.get("/orgs/{org_id}/documents/{document_id}/text")
async def document_text(
    document_id: UUID,
    access: Viewer,
    db: Db,
    after: Annotated[int, Query(ge=-1)] = -1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> PassagePage:
    """What the search will see, in reading order."""
    async with db.tenant(access.context) as c:
        await load_document(c, document_id)
        rows = (
            await c.execute(
                text(
                    "SELECT ordinal, heading_path, page_from, page_to, content FROM chunks WHERE document_id = :d AND ordinal > :a ORDER BY ordinal LIMIT :n"
                ),
                {"d": document_id, "a": after, "n": limit + 1},
            )
        ).all()
    found = [PassageOut(**r._mapping) for r in rows[:limit]]
    return PassagePage(passages=found, next_after=found[-1].ordinal if len(rows) > limit else None)


@router.patch("/orgs/{org_id}/documents/{document_id}")
async def change_document(document_id: UUID, body: ChangeDocument, access: Member, db: Db) -> DocumentOut:
    """Only the fields that are sent. A null folder means the top level."""
    sent = body.model_fields_set
    async with db.tenant(access.context) as c:
        before = await _writable(c, document_id)
        if "folder_id" in sent:
            if (
                body.folder_id
                and not (
                    await c.execute(
                        text("SELECT 1 FROM folders WHERE id = :f AND kb_id = :k"),
                        {"f": body.folder_id, "k": before.kb_id},
                    )
                ).first()
            ):
                raise not_found()
            await c.execute(
                text("UPDATE documents SET folder_id = :f WHERE id = :d"), {"f": body.folder_id, "d": document_id}
            )
        if body.title is not None and body.title != before.title:
            await c.execute(text("UPDATE documents SET title = :t WHERE id = :d"), {"t": body.title, "d": document_id})
            await record(c, access, "document.renamed", "document", document_id, before=before.title, name=body.title)
        if body.tags is not None:
            await _set_tags(c, access, document_id, body.tags)
        if body.archived is not None and body.archived != before.archived:
            await c.execute(
                text("UPDATE documents SET archived_at = CASE WHEN :a THEN now() END WHERE id = :d"),
                {"a": body.archived, "d": document_id},
            )
            await record(
                c,
                access,
                "document.archived" if body.archived else "document.unarchived",
                "document",
                document_id,
                name=body.title or before.title,
            )
        return await load_document(c, document_id)


async def _set_tags(c: AsyncConnection, access: Member, document_id: UUID, names: list[str]) -> None:
    org = access.context.org_id
    await c.execute(text("DELETE FROM document_tags WHERE document_id = :d"), {"d": document_id})
    if names:
        await c.execute(
            text("INSERT INTO tags (org_id, name) SELECT :o, unnest(CAST(:n AS citext[])) ON CONFLICT DO NOTHING"),
            {"o": org, "n": names},
        )
        await c.execute(
            text(
                "INSERT INTO document_tags (org_id, document_id, tag_id) SELECT :o, :d, id FROM tags WHERE name = ANY (CAST(:n AS citext[]))"
            ),
            {"o": org, "d": document_id, "n": names},
        )


@router.get("/orgs/{org_id}/tags")
async def tags(access: Viewer, db: Db) -> list[str]:
    """Only tags of documents this person can read."""
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text(
                "SELECT DISTINCT t.name::text AS name FROM tags t JOIN document_tags dt ON dt.tag_id = t.id ORDER BY 1 LIMIT 500"
            )
        )
        return [r.name for r in rows]


@router.delete("/orgs/{org_id}/documents/{document_id}", status_code=204)
async def delete_document(document_id: UUID, access: Member, db: Db) -> None:
    org = access.context.org_id
    async with db.tenant(access.context) as c:
        before = await _writable(c, document_id)
        await c.execute(text("DELETE FROM documents WHERE id = :d"), {"d": document_id})
        await enqueue(
            c, org, "storage.delete", str(document_id), {"prefix": document_prefix(org, before.kb_id, document_id)}
        )
        await record(c, access, "document.deleted", "document", document_id, name=before.title)


@router.post("/orgs/{org_id}/documents/{document_id}/reprocess", status_code=202)
async def reprocess(document_id: UUID, access: Member, db: Db) -> DocumentOut:
    async with db.tenant(access.context) as c:
        before = await _writable(c, document_id)
        if before.status not in ("ready", "failed"):
            raise AppError(409, "already_processing", "This document is already being processed.")
        version = (
            await c.execute(
                text(
                    "UPDATE document_versions SET status = 'queued', error = NULL WHERE document_id = :d AND version = :n RETURNING id"
                ),
                {"d": document_id, "n": before.version},
            )
        ).scalar_one()
        await enqueue(c, access.context.org_id, KIND, f"{version}:{uuid4()}", {"version_id": str(version)})
        return await load_document(c, document_id)


# ----- Versions -----


@router.get("/orgs/{org_id}/documents/{document_id}/versions")
async def versions(document_id: UUID, access: Viewer, db: Db) -> list[VersionOut]:
    async with db.tenant(access.context) as c:
        await load_document(c, document_id)
        rows = await c.execute(
            text(
                "SELECT v.id, v.version, v.file_name, v.byte_size AS size, v.status, v.error, coalesce(v.id = d.current_version_id, false) AS current, u.name AS author, v.created_at"
                " FROM document_versions v JOIN documents d ON d.id = v.document_id LEFT JOIN users u ON u.id = v.created_by WHERE v.document_id = :d ORDER BY v.version DESC"
            ),
            {"d": document_id},
        )
        return [VersionOut(**r._mapping) for r in rows]


@router.post("/orgs/{org_id}/documents/{document_id}/versions/{version_id}/restore", status_code=201)
async def restore(document_id: UUID, version_id: UUID, access: Member, db: Db) -> DocumentOut:
    """An old version becomes the newest one. Nothing in between is lost."""
    async with db.tenant(access.context) as c:
        before = await _writable(c, document_id)
        await c.execute(text("SELECT 1 FROM documents WHERE id = :d FOR UPDATE"), {"d": document_id})
        new = (
            await c.execute(
                text(
                    "INSERT INTO document_versions (org_id, document_id, version, storage_key, sha256, mime_type, byte_size, file_name, created_by)"
                    " SELECT org_id, document_id, (SELECT max(version) + 1 FROM document_versions WHERE document_id = :d), storage_key, sha256, mime_type, byte_size, file_name, :u"
                    " FROM document_versions WHERE id = :v AND document_id = :d AND version < :last RETURNING id, version"
                ),
                {"d": document_id, "v": version_id, "u": access.user_id, "last": before.version},
            )
        ).first()
        if new is None:
            raise not_found()
        await enqueue(c, access.context.org_id, KIND, str(new.id), {"version_id": str(new.id)})
        await record(
            c, access, "document.version_added", "document", document_id, name=before.title, version=str(new.version)
        )
        return await load_document(c, document_id)


@router.get("/orgs/{org_id}/documents/{document_id}/versions/{version_id}/file", response_class=StreamingResponse)
async def download(document_id: UUID, version_id: UUID, request: Request, access: Viewer, db: Db) -> StreamingResponse:
    async with db.tenant(access.context) as c:
        row = (
            await c.execute(
                text(
                    "SELECT storage_key, file_name, mime_type, byte_size FROM document_versions WHERE id = :v AND document_id = :d"
                ),
                {"v": version_id, "d": document_id},
            )
        ).first()
    if row is None:
        raise not_found()
    storage: LocalStorage = request.app.state.storage
    body: AsyncIterator[bytes] = storage.read(row.storage_key)
    # Always a download, never shown inside the application: the file comes from a stranger.
    headers = {
        "content-disposition": f"attachment; filename=\"document\"; filename*=UTF-8''{quote(row.file_name)}",
        "content-length": str(row.byte_size),
        "content-security-policy": "sandbox; default-src 'none'",
    }
    return StreamingResponse(body, media_type=row.mime_type, headers=headers)


# ----- Access -----


@router.get("/orgs/{org_id}/documents/{document_id}/access")
async def document_access(document_id: UUID, access: Member, db: Db) -> DocumentAccess:
    async with db.tenant(access.context) as c:
        document = await _writable(c, document_id)
        rows = await c.execute(
            text("SELECT principal_id, level FROM document_grants WHERE document_id = :d ORDER BY principal_id"),
            {"d": document_id},
        )
        return DocumentAccess(restricted=document.restricted, grants=[DocumentGrant(**r._mapping) for r in rows])


@router.put("/orgs/{org_id}/documents/{document_id}/access", status_code=204)
async def set_document_access(document_id: UUID, body: DocumentAccess, access: Member, db: Db) -> None:
    """Whoever restricts a document keeps the right to change it."""
    if access.role < Role.editor:
        raise AppError(403, "forbidden", "Your role does not allow this.")
    async with db.tenant(access.context) as c:
        before = await _writable(c, document_id)
        wanted = {g.principal_id: g.level for g in body.grants}
        if len(wanted) != len(body.grants):
            raise AppError(422, "unknown_principal", "A person or team is listed twice.")
        if body.restricted:
            wanted[access.user_id] = "write"
        await known_principals(c, access.context.org_id, list(wanted))
        key = {"o": access.context.org_id, "d": document_id}
        if wanted:  # first the own grant, then the rest, then the restriction
            order = sorted(wanted.items(), key=lambda g: g[0] != access.user_id)
            await c.execute(
                text(
                    "INSERT INTO document_grants VALUES (:o, :d, :p, :l) ON CONFLICT (document_id, principal_id) DO UPDATE SET level = excluded.level"
                ),
                [key | {"p": p, "l": level} for p, level in order],
            )
        await c.execute(
            text("UPDATE documents SET restricted = :r WHERE id = :d"), {"r": body.restricted, "d": document_id}
        )
        await c.execute(
            text(
                "DELETE FROM document_grants WHERE document_id = :d AND NOT principal_id = ANY (CAST(:keep AS uuid[]))"
            ),
            {"d": document_id, "keep": list(wanted)},
        )
        await record(c, access, "document.access_changed", "document", document_id, name=before.title)
