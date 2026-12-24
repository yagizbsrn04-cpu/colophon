"""An organization and the people, teams, keys and history in it. The database repeats every rule stated here."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import text

from app.core import ratelimit as limits
from app.core.errors import AppError
from app.core.security import new_token, token_hash

from .access import KEY_PREFIX, Admin, Db, Limiter, Member, Role, SignedIn
from .accounts import make_slug
from .audit import record
from .schemas import (
    AuditEntry,
    AuditPage,
    ChangeRole,
    CreateKey,
    InvitationCreated,
    InvitationOut,
    Invite,
    Joined,
    KeyCreated,
    KeyOut,
    MemberOut,
    Rename,
    TeamOut,
)

router = APIRouter(tags=["organization"])


def _not_found() -> AppError:
    return AppError(404, "not_found", "Not Found")


@router.post("/orgs", status_code=201)
async def create_organization(body: Rename, person: SignedIn, db: Db, limiter: Limiter) -> Joined:
    await limiter.check(limits.SIGN_UP, str(person.user_id))
    async with db.without_tenant() as c:
        org = await c.execute(
            text("SELECT app.create_organization(:u, :n, :s)"),
            {"u": person.user_id, "n": body.name, "s": make_slug(body.name)},
        )
        return Joined(organization_id=org.scalar_one())


@router.patch("/orgs/{org_id}", status_code=204)
async def rename_organization(body: Rename, access: Admin, db: Db) -> None:
    org = access.context.org_id
    async with db.tenant(access.context) as c:
        await c.execute(text("UPDATE organizations SET name = :n WHERE id = :o"), {"n": body.name, "o": org})
        await record(c, access, "organization.renamed", "organization", org, name=body.name)


# ----- Members -----


@router.get("/orgs/{org_id}/members")
async def members(access: Member, db: Db) -> list[MemberOut]:
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text(
                "SELECT m.user_id, u.name, u.email::text, m.role FROM memberships m JOIN users u ON u.id = m.user_id"
                " WHERE m.org_id = :o ORDER BY u.name, u.id"
            ),
            {"o": access.context.org_id},
        )
        return [MemberOut(**r._mapping) for r in rows]


@router.patch("/orgs/{org_id}/members/{user_id}", status_code=204)
async def change_role(user_id: UUID, body: ChangeRole, access: Admin, db: Db) -> None:
    async with db.tenant(access.context) as c:
        key = {"o": access.context.org_id, "u": user_id}
        before = (
            await c.execute(text("SELECT role FROM memberships WHERE org_id = :o AND user_id = :u"), key)
        ).scalar()
        if before is None:
            raise _not_found()
        if access.role < Role.owner and "owner" in (before, body.role):
            raise AppError(403, "forbidden", "Only an owner can add or change an owner.")
        await c.execute(
            text("UPDATE memberships SET role = :r WHERE org_id = :o AND user_id = :u"), key | {"r": body.role}
        )
        await record(c, access, "member.role_changed", "user", user_id, before=before, after=body.role)


@router.delete("/orgs/{org_id}/members/{user_id}", status_code=204)
async def remove_member(user_id: UUID, access: Member, db: Db) -> None:
    """Admins remove others; anyone may leave."""
    if user_id != access.user_id and access.role < Role.admin:
        raise AppError(403, "forbidden", "Your role does not allow this.")
    async with db.tenant(access.context) as c:
        key = {"o": access.context.org_id, "u": user_id}
        row = (
            await c.execute(
                text(
                    "SELECT m.role, u.name FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.org_id = :o AND m.user_id = :u"
                ),
                key,
            )
        ).first()
        if row is None:
            raise _not_found()
        if row.role == "owner" and access.role < Role.owner:
            raise AppError(403, "forbidden", "Only an owner can remove an owner.")
        # First the record: after leaving, the person may not write to this organization.
        await record(c, access, "member.removed", "user", user_id, name=row.name)
        await c.execute(text("DELETE FROM memberships WHERE org_id = :o AND user_id = :u"), key)


# ----- Invitations -----


@router.get("/orgs/{org_id}/invitations")
async def invitations(access: Admin, db: Db) -> list[InvitationOut]:
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text(
                "SELECT id, email::text, role, expires_at FROM invitations WHERE accepted_at IS NULL AND expires_at > now() ORDER BY expires_at DESC LIMIT 200"
            )
        )
        return [InvitationOut(**r._mapping) for r in rows]


@router.post("/orgs/{org_id}/invitations", status_code=201)
async def invite(body: Invite, access: Admin, db: Db, limiter: Limiter) -> InvitationCreated:
    """A second invitation to the same address replaces the first, whose link stops working."""
    await limiter.check(limits.INVITE, str(access.context.org_id))
    token = new_token()
    async with db.tenant(access.context) as c:
        member = await c.execute(
            text(
                "SELECT 1 FROM memberships m JOIN users u ON u.id = m.user_id WHERE m.org_id = :o AND u.email = CAST(:e AS citext)"
            ),
            {"o": access.context.org_id, "e": body.email},
        )
        if member.first():
            raise AppError(409, "already_member", "This person is already a member.")
        await c.execute(
            text("DELETE FROM invitations WHERE email = CAST(:e AS citext) AND accepted_at IS NULL"), {"e": body.email}
        )
        row = (
            await c.execute(
                text(
                    "INSERT INTO invitations (org_id, email, role, token_hash, expires_at) VALUES (:o, :e, :r, :h, now() + interval '7 days')"
                    " RETURNING id, email::text, role, expires_at"
                ),
                {"o": access.context.org_id, "e": body.email, "r": body.role, "h": token_hash(token)},
            )
        ).one()
        await record(c, access, "invitation.created", "invitation", row.id, email=body.email, role=body.role)
        return InvitationCreated(**row._mapping, token=token)


@router.delete("/orgs/{org_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(invitation_id: UUID, access: Admin, db: Db) -> None:
    async with db.tenant(access.context) as c:
        email = (
            await c.execute(
                text("DELETE FROM invitations WHERE id = :i AND accepted_at IS NULL RETURNING email::text"),
                {"i": invitation_id},
            )
        ).scalar()
        if email is None:
            raise _not_found()
        await record(c, access, "invitation.revoked", "invitation", invitation_id, email=email)


# ----- Teams -----


@router.get("/orgs/{org_id}/teams")
async def teams(access: Member, db: Db) -> list[TeamOut]:
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text(
                "SELECT t.id, t.name, ARRAY(SELECT user_id FROM team_members m WHERE m.team_id = t.id ORDER BY user_id) AS member_ids FROM teams t ORDER BY t.name"
            )
        )
        return [TeamOut(**r._mapping) for r in rows]


@router.post("/orgs/{org_id}/teams", status_code=201)
async def create_team(body: Rename, access: Admin, db: Db) -> TeamOut:
    async with db.tenant(access.context) as c:
        team = (
            await c.execute(
                text("INSERT INTO teams (org_id, name) VALUES (:o, :n) RETURNING id"),
                {"o": access.context.org_id, "n": body.name},
            )
        ).scalar_one()
        await record(c, access, "team.created", "team", team, name=body.name)
        return TeamOut(id=team, name=body.name, member_ids=[])


@router.delete("/orgs/{org_id}/teams/{team_id}", status_code=204)
async def delete_team(team_id: UUID, access: Admin, db: Db) -> None:
    async with db.tenant(access.context) as c:
        name = (await c.execute(text("DELETE FROM teams WHERE id = :t RETURNING name"), {"t": team_id})).scalar()
        if name is None:
            raise _not_found()
        await record(c, access, "team.deleted", "team", team_id, name=name)


@router.put("/orgs/{org_id}/teams/{team_id}/members/{user_id}", status_code=204)
async def add_to_team(team_id: UUID, user_id: UUID, access: Admin, db: Db) -> None:
    async with db.tenant(access.context) as c:
        values = {"o": access.context.org_id, "t": team_id, "u": user_id}
        found = (
            await c.execute(
                text(
                    "SELECT t.name AS team, u.name FROM teams t, memberships m JOIN users u ON u.id = m.user_id WHERE t.id = :t AND m.org_id = :o AND m.user_id = :u"
                ),
                values,
            )
        ).first()
        if found is None:
            raise _not_found()
        added = await c.execute(text("INSERT INTO team_members VALUES (:o, :t, :u) ON CONFLICT DO NOTHING"), values)
        if added.rowcount:
            await record(c, access, "team.member_added", "team", team_id, name=found.name, team=found.team)


@router.delete("/orgs/{org_id}/teams/{team_id}/members/{user_id}", status_code=204)
async def remove_from_team(team_id: UUID, user_id: UUID, access: Admin, db: Db) -> None:
    async with db.tenant(access.context) as c:
        found = (
            await c.execute(
                text(
                    "DELETE FROM team_members m USING teams t, users u WHERE m.team_id = :t AND m.user_id = :u AND t.id = m.team_id AND u.id = m.user_id"
                    " RETURNING t.name AS team, u.name"
                ),
                {"t": team_id, "u": user_id},
            )
        ).first()
        if found is None:
            raise _not_found()
        await record(c, access, "team.member_removed", "team", team_id, name=found.name, team=found.team)


# ----- API keys -----

_KEYS = (
    "SELECT k.id, k.name, k.prefix, CASE WHEN 'write' = ANY (k.scopes) THEN 'write' ELSE 'read' END AS access, u.name AS owner, k.last_used_at"
    " FROM api_keys k JOIN users u ON u.id = k.user_id WHERE k.revoked_at IS NULL"
)


@router.get("/orgs/{org_id}/api-keys")
async def api_keys(access: Member, db: Db) -> list[KeyOut]:
    """Admins see all keys; others see their own. The database decides."""
    async with db.tenant(access.context) as c:
        return [KeyOut(**r._mapping) for r in await c.execute(text(_KEYS + " ORDER BY k.name, k.id"))]


@router.post("/orgs/{org_id}/api-keys", status_code=201)
async def create_api_key(body: CreateKey, access: Member, db: Db) -> KeyCreated:
    """A key acts for the person who made it and never has more rights than that person has at the moment of use."""
    key = new_token(KEY_PREFIX)
    async with db.tenant(access.context) as c:
        created = (
            await c.execute(
                text(
                    "INSERT INTO api_keys (org_id, user_id, name, prefix, key_hash, scopes) VALUES (:o, :u, :n, :p, :h, :s) RETURNING id"
                ),
                {
                    "o": access.context.org_id,
                    "u": access.user_id,
                    "n": body.name,
                    "p": key[:10],
                    "h": token_hash(key),
                    "s": ["read"] if body.access == "read" else ["read", "write"],
                },
            )
        ).scalar_one()
        await record(c, access, "api_key.created", "api_key", created, name=body.name, access=body.access)
        row = (await c.execute(text(_KEYS + " AND k.id = :i"), {"i": created})).one()
        return KeyCreated(**row._mapping, key=key)


@router.delete("/orgs/{org_id}/api-keys/{key_id}", status_code=204)
async def revoke_api_key(key_id: UUID, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        name = (
            await c.execute(
                text("UPDATE api_keys SET revoked_at = now() WHERE id = :i AND revoked_at IS NULL RETURNING name"),
                {"i": key_id},
            )
        ).scalar()
        if name is None:
            raise _not_found()
        await record(c, access, "api_key.revoked", "api_key", key_id, name=name)


# ----- History -----


@router.get("/orgs/{org_id}/audit")
async def audit(
    access: Admin,
    db: Db,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AuditPage:
    async with db.tenant(access.context) as c:
        rows = (
            await c.execute(
                text(
                    "SELECT a.id, a.action, u.name AS actor, a.detail, a.created_at FROM audit_log a LEFT JOIN users u ON u.id = a.actor_id"
                    " WHERE a.org_id = :o AND (CAST(:before AS bigint) IS NULL OR a.id < :before) ORDER BY a.id DESC LIMIT :n"
                ),
                {"o": access.context.org_id, "before": before, "n": limit + 1},
            )
        ).all()
    entries = [AuditEntry(**r._mapping) for r in rows[:limit]]
    return AuditPage(entries=entries, next_before=entries[-1].id if len(rows) > limit else None)
