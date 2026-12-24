"""Knowledge bases, who may use them, and their folders."""

from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.identity.access import Admin, Db, Member, Role, Viewer
from app.identity.audit import record
from app.jobs.queue import enqueue

from .schemas import BaseOut, ChangeBase, CreateBase, CreateFolder, FolderOut, Grant, SetGrants

router = APIRouter(tags=["knowledge bases"])
_BASES = """
SELECT k.id, k.name, coalesce(k.description, '') AS description, (ARRAY['read', 'write', 'manage'])[app.kb_level(k.id)] AS level,
       coalesce(app.kb_level(k.id), 0) >= 2 AND app.member_role() <> 'viewer' AS can_write,
       (SELECT count(*) FROM documents d WHERE d.kb_id = k.id AND d.archived_at IS NULL) AS documents
FROM knowledge_bases k"""


def not_found() -> AppError:
    return AppError(404, "not_found", "Not Found")


async def known_principals(c: AsyncConnection, org: UUID, wanted: list[UUID]) -> None:
    """A grant to an unknown id would be a silent mistake."""
    found = await c.execute(
        text(
            "SELECT count(*) FROM unnest(CAST(:ids AS uuid[])) i WHERE i = :o OR EXISTS (SELECT 1 FROM teams t WHERE t.id = i)"
            " OR EXISTS (SELECT 1 FROM memberships m WHERE m.org_id = :o AND m.user_id = i)"
        ),
        {"ids": wanted, "o": org},
    )
    if len(set(wanted)) != len(wanted) or found.scalar_one() != len(wanted):
        raise AppError(422, "unknown_principal", "A person or team in the list does not exist.")


@router.get("/orgs/{org_id}/knowledge-bases")
async def list_bases(access: Viewer, db: Db) -> list[BaseOut]:
    async with db.tenant(access.context) as c:
        return [BaseOut(**r._mapping) for r in await c.execute(text(_BASES + " ORDER BY lower(k.name), k.id"))]


@router.post("/orgs/{org_id}/knowledge-bases", status_code=201)
async def create_base(body: CreateBase, access: Admin, db: Db) -> BaseOut:
    org = access.context.org_id
    async with db.tenant(access.context) as c:
        kb = (
            await c.execute(
                text(
                    "INSERT INTO knowledge_bases (org_id, workspace_id, name, description) SELECT :o, id, :n, :d FROM workspaces ORDER BY id LIMIT 1 RETURNING id"
                ),
                {"o": org, "n": body.name, "d": body.description},
            )
        ).scalar_one()
        grants = [{"o": org, "k": kb, "p": access.user_id, "l": "manage"}]
        if body.everyone:
            grants.append({"o": org, "k": kb, "p": org, "l": "write"})
        await c.execute(text("INSERT INTO kb_grants VALUES (:o, :k, :p, :l)"), grants)
        await record(c, access, "knowledge_base.created", "knowledge_base", kb, name=body.name)
        return BaseOut(**(await c.execute(text(_BASES + " WHERE k.id = :k"), {"k": kb})).one()._mapping)


@router.patch("/orgs/{org_id}/knowledge-bases/{kb_id}", status_code=204)
async def change_base(kb_id: UUID, body: ChangeBase, access: Admin, db: Db) -> None:
    async with db.tenant(access.context) as c:
        name = (
            await c.execute(
                text(
                    "UPDATE knowledge_bases SET name = coalesce(:n, name), description = coalesce(:d, description) WHERE id = :k RETURNING name"
                ),
                {"n": body.name, "d": body.description, "k": kb_id},
            )
        ).scalar()
        if name is None:
            raise not_found()
        await record(c, access, "knowledge_base.changed", "knowledge_base", kb_id, name=name)


@router.delete("/orgs/{org_id}/knowledge-bases/{kb_id}", status_code=204)
async def delete_base(kb_id: UUID, access: Admin, db: Db) -> None:
    """Deletes every document in it, including restricted ones the administrator cannot read."""
    org = access.context.org_id
    async with db.tenant(access.context) as c:
        if (await c.execute(text("SELECT 1 FROM connectors WHERE kb_id = :k"), {"k": kb_id})).first():
            raise AppError(409, "connected", "Remove the connection under Integrations. The documents go with it.")
        name = (
            await c.execute(text("DELETE FROM knowledge_bases WHERE id = :k RETURNING name"), {"k": kb_id})
        ).scalar()
        if name is None:
            raise not_found()
        await enqueue(c, org, "storage.delete", str(kb_id), {"prefix": f"{org}/{kb_id}"})
        await record(c, access, "knowledge_base.deleted", "knowledge_base", kb_id, name=name)


async def _may_manage(c: AsyncConnection, access: Member, kb_id: UUID) -> None:
    row = (await c.execute(text("SELECT app.manages_kb(id) FROM knowledge_bases WHERE id = :k"), {"k": kb_id})).first()
    if row is None:
        raise not_found()
    if not row[0] and access.role < Role.admin:
        raise AppError(403, "forbidden", "Your role does not allow this.")


@router.get("/orgs/{org_id}/knowledge-bases/{kb_id}/access")
async def base_access(kb_id: UUID, access: Member, db: Db) -> list[Grant]:
    async with db.tenant(access.context) as c:
        await _may_manage(c, access, kb_id)
        return [
            Grant(**r._mapping)
            for r in await c.execute(
                text("SELECT principal_id, level FROM kb_grants WHERE kb_id = :k ORDER BY principal_id"), {"k": kb_id}
            )
        ]


@router.put("/orgs/{org_id}/knowledge-bases/{kb_id}/access", status_code=204)
async def set_base_access(kb_id: UUID, body: SetGrants, access: Member, db: Db) -> None:
    org = access.context.org_id
    async with db.tenant(access.context) as c:
        await _may_manage(c, access, kb_id)
        await known_principals(c, org, [g.principal_id for g in body.grants])
        if access.role < Role.admin and not any(
            g.principal_id in access.context.principals and g.level == "manage" for g in body.grants
        ):
            raise AppError(422, "would_lock_out", "Keep your own access, or ask an administrator to change it.")
        # Upsert before delete: a manager without the admin role would otherwise lose the right to write the new list.
        if body.grants:
            await c.execute(
                text(
                    "INSERT INTO kb_grants VALUES (:o, :k, :p, :l) ON CONFLICT (kb_id, principal_id) DO UPDATE SET level = excluded.level"
                ),
                [
                    {"o": org, "k": kb_id, "p": g.principal_id, "l": g.level}
                    for g in sorted(body.grants, key=lambda g: g.level != "manage")
                ],
            )
        await c.execute(
            text("DELETE FROM kb_grants WHERE kb_id = :k AND NOT principal_id = ANY (CAST(:keep AS uuid[]))"),
            {"k": kb_id, "keep": [g.principal_id for g in body.grants]},
        )
        name = (await c.execute(text("SELECT name FROM knowledge_bases WHERE id = :k"), {"k": kb_id})).scalar()
        await record(
            c,
            access,
            "knowledge_base.access_changed",
            "knowledge_base",
            kb_id,
            name=name or "",
            entries=str(len(body.grants)),
        )


# ----- Folders -----


@router.get("/orgs/{org_id}/knowledge-bases/{kb_id}/folders")
async def folders(kb_id: UUID, access: Viewer, db: Db) -> list[FolderOut]:
    async with db.tenant(access.context) as c:
        return [
            FolderOut(**r._mapping)
            for r in await c.execute(
                text("SELECT id, parent_id, name FROM folders WHERE kb_id = :k ORDER BY lower(name)"), {"k": kb_id}
            )
        ]


async def writable_base(c: AsyncConnection, kb_id: UUID) -> None:
    level = (
        await c.execute(text("SELECT coalesce(app.kb_level(id), 0) FROM knowledge_bases WHERE id = :k"), {"k": kb_id})
    ).scalar()
    if level is None:
        raise not_found()
    if level < 2:
        raise AppError(403, "forbidden", "You can only read this knowledge base.")


@router.post("/orgs/{org_id}/knowledge-bases/{kb_id}/folders", status_code=201)
async def create_folder(kb_id: UUID, body: CreateFolder, access: Member, db: Db) -> FolderOut:
    require_editor(access)
    async with db.tenant(access.context) as c:
        await writable_base(c, kb_id)
        if body.parent_id:
            depth = await c.execute(
                text(
                    "WITH RECURSIVE up AS (SELECT id, parent_id, 1 AS n FROM folders WHERE id = :p AND kb_id = :k UNION ALL SELECT f.id, f.parent_id, n + 1 FROM folders f JOIN up ON f.id = up.parent_id) SELECT max(n) FROM up"
                ),
                {"p": body.parent_id, "k": kb_id},
            )
            if (levels := depth.scalar()) is None:
                raise not_found()
            if levels >= 8:
                raise AppError(422, "too_deep", "Folders can be eight levels deep.")
        folder = (
            await c.execute(
                text(
                    "INSERT INTO folders (org_id, kb_id, parent_id, name) VALUES (:o, :k, :p, :n) RETURNING id, parent_id, name"
                ),
                {"o": access.context.org_id, "k": kb_id, "p": body.parent_id, "n": body.name},
            )
        ).one()
        return FolderOut(**folder._mapping)


@router.delete("/orgs/{org_id}/folders/{folder_id}", status_code=204)
async def delete_folder(folder_id: UUID, access: Member, db: Db) -> None:
    """Only an empty one. The database also refuses if it holds a document this person cannot see."""
    require_editor(access)
    async with db.tenant(access.context) as c:
        kb = (await c.execute(text("SELECT kb_id FROM folders WHERE id = :f"), {"f": folder_id})).scalar()
        if kb is None:
            raise not_found()
        await writable_base(c, kb)
        if (await c.execute(text("SELECT 1 FROM folders WHERE parent_id = :f"), {"f": folder_id})).first():
            raise AppError(409, "not_empty", "Empty the folder first.")
        try:
            await c.execute(text("DELETE FROM folders WHERE id = :f"), {"f": folder_id})
        except IntegrityError as exc:
            raise AppError(409, "not_empty", "Empty the folder first.") from exc


def require_editor(access: Member) -> None:
    if access.role < Role.editor:
        raise AppError(403, "forbidden", "Your role does not allow this.")
