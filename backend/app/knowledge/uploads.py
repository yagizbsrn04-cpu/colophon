"""Receiving files. A file is checked before anything about it is stored."""

import asyncio
import hashlib
from pathlib import Path
from typing import Annotated
from urllib.parse import unquote
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Query, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.core.ratelimit import Limit
from app.identity.access import Access, Db, Limiter, Role, Viewer
from app.identity.audit import record
from app.ingestion.process import KIND
from app.jobs.queue import enqueue

from .bases import not_found, writable_base
from .documents import load_document
from .filetypes import FileType, detect
from .schemas import DocumentOut
from .storage import LocalStorage, document_prefix

router = APIRouter(tags=["documents"])
UPLOADS = Limit("upload", 300, 600)
FileName = Annotated[str, Header(alias="x-file-name", max_length=2000, description="Percent-encoded UTF-8")]


def _file_name(raw: str) -> str:
    name = (
        "".join(ch for ch in unquote(raw, errors="replace") if ch.isprintable())
        .replace("\\", "/")
        .rpartition("/")[2]
        .strip()
    )
    if not name or len(name) > 300:
        raise AppError(422, "file_name", "The file name is missing or too long.")
    return name


async def _receive(request: Request, target: Path) -> tuple[int, bytes]:
    if request.headers.get("content-type") != "application/octet-stream":
        raise AppError(415, "file_type", "Send the file as application/octet-stream.")
    digest, size = hashlib.sha256(), 0
    with await asyncio.to_thread(target.open, "wb") as file:
        async for block in request.stream():
            digest.update(block)
            size += len(block)
            await asyncio.to_thread(file.write, block)
    return size, digest.digest()


async def _add_version(
    c: AsyncConnection,
    access: Access,
    document: UUID,
    number: int,
    key: str,
    name: str,
    kind: FileType,
    size: int,
    digest: bytes,
) -> None:
    version = UUID(key.rpartition("/")[2])
    await c.execute(
        text(
            "INSERT INTO document_versions (id, org_id, document_id, version, storage_key, sha256, mime_type, byte_size, file_name, created_by)"
            " VALUES (:v, :o, :d, :n, :key, :sha, :mime, :size, :name, :u)"
        ),
        {
            "v": version,
            "o": access.context.org_id,
            "d": document,
            "n": number,
            "key": key,
            "sha": digest,
            "mime": kind.mime,
            "size": size,
            "name": name,
            "u": access.user_id,
        },
    )
    await enqueue(c, access.context.org_id, KIND, str(version), {"version_id": str(version)})


async def _same_file(c: AsyncConnection, kb: UUID, digest: bytes) -> None:
    """Looks only at documents this person can read, so it reveals nothing about others."""
    twin = await c.execute(
        text(
            "SELECT 1 FROM documents d JOIN LATERAL (SELECT sha256 FROM document_versions v WHERE v.document_id = d.id ORDER BY version DESC LIMIT 1) v ON true"
            " WHERE d.kb_id = :k AND d.archived_at IS NULL AND v.sha256 = :s LIMIT 1"
        ),
        {"k": kb, "s": digest},
    )
    if twin.first():
        raise AppError(409, "duplicate_file", "This exact file is already here.")


@router.post("/orgs/{org_id}/knowledge-bases/{kb_id}/documents", status_code=201)
async def upload(
    kb_id: UUID,
    request: Request,
    x_file_name: FileName,
    access: Viewer,
    db: Db,
    limiter: Limiter,
    folder_id: Annotated[UUID | None, Query()] = None,
) -> DocumentOut:
    if access.role < Role.editor:
        raise AppError(403, "forbidden", "Your role does not allow this.")
    await limiter.check(UPLOADS, str(access.user_id))
    name = _file_name(x_file_name)
    async with db.tenant(access.context) as c:  # before reading 50 MB from someone who may not store them
        await writable_base(c, kb_id)
        if (
            folder_id
            and not (
                await c.execute(
                    text("SELECT 1 FROM folders WHERE id = :f AND kb_id = :k"), {"f": folder_id, "k": kb_id}
                )
            ).first()
        ):
            raise not_found()
    storage: LocalStorage = request.app.state.storage
    temporary, document, version = storage.temporary(), uuid4(), uuid4()
    key = f"{document_prefix(access.context.org_id, kb_id, document)}/{version}"
    try:
        size, digest = await _receive(request, temporary)
        kind = await asyncio.to_thread(detect, temporary, name)
        await storage.adopt(temporary, key)
        try:
            async with db.tenant(access.context) as c:
                await _same_file(c, kb_id, digest)
                await c.execute(
                    text(
                        "INSERT INTO documents (id, org_id, kb_id, folder_id, title, created_by) VALUES (:d, :o, :k, :f, :t, :u)"
                    ),
                    {
                        "d": document,
                        "o": access.context.org_id,
                        "k": kb_id,
                        "f": folder_id,
                        "t": name,
                        "u": access.user_id,
                    },
                )
                await _add_version(c, access, document, 1, key, name, kind, size, digest)
                await record(c, access, "document.uploaded", "document", document, name=name)
                return await load_document(c, document)
        except BaseException:
            await storage.delete_prefix(key.rpartition("/")[0])
            raise
    finally:
        await asyncio.to_thread(temporary.unlink, missing_ok=True)


@router.post("/orgs/{org_id}/documents/{document_id}/versions", status_code=201)
async def upload_version(
    document_id: UUID, request: Request, x_file_name: FileName, access: Viewer, db: Db, limiter: Limiter
) -> DocumentOut:
    if access.role < Role.editor:
        raise AppError(403, "forbidden", "Your role does not allow this.")
    await limiter.check(UPLOADS, str(access.user_id))
    name = _file_name(x_file_name)
    async with db.tenant(access.context) as c:
        before = await load_document(c, document_id)
        if not before.can_write:
            raise AppError(403, "forbidden", "You can only read this document.")
    storage: LocalStorage = request.app.state.storage
    temporary = storage.temporary()
    key = f"{document_prefix(access.context.org_id, before.kb_id, document_id)}/{uuid4()}"
    try:
        size, digest = await _receive(request, temporary)
        kind = await asyncio.to_thread(detect, temporary, name)
        await storage.adopt(temporary, key)
        try:
            async with db.tenant(access.context) as c:
                # The row lock gives two uploads at the same moment different numbers
                await c.execute(text("SELECT 1 FROM documents WHERE id = :d FOR UPDATE"), {"d": document_id})
                last = (
                    await c.execute(
                        text(
                            "SELECT version, sha256 FROM document_versions WHERE document_id = :d ORDER BY version DESC LIMIT 1"
                        ),
                        {"d": document_id},
                    )
                ).first()
                if last is None:
                    raise not_found()
                if last.sha256 == digest:
                    raise AppError(409, "duplicate_file", "This exact file is already here.")
                await _add_version(c, access, document_id, last.version + 1, key, name, kind, size, digest)
                await record(
                    c,
                    access,
                    "document.version_added",
                    "document",
                    document_id,
                    name=before.title,
                    version=str(last.version + 1),
                )
                return await load_document(c, document_id)
        except BaseException:
            await storage.delete_prefix(key)
            raise
    finally:
        await asyncio.to_thread(temporary.unlink, missing_ok=True)
