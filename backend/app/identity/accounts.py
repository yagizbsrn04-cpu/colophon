"""Sign-up, sign-in, the own account and joining by invitation."""

import logging
import re
import secrets
from ipaddress import ip_address
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from psycopg.errors import UniqueViolation
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import ratelimit as limits
from app.core.database import Database
from app.core.errors import AppError
from app.core.security import hash_password, is_guessable, new_token, token_hash, verify_password
from app.core.settings import Settings

from .access import Config, Db, Limiter, SignedIn, client_address, same_origin
from .schemas import (
    ChangePassword,
    InvitationPreview,
    InvitationToken,
    JoinAsNew,
    Joined,
    Me,
    OrganizationOut,
    Rename,
    SessionOut,
    SignIn,
    SignUp,
)

log = logging.getLogger("app.accounts")
router = APIRouter(tags=["account"], dependencies=[Depends(same_origin)])
INVALID_INVITATION = "This invitation is not valid any more. Ask for a new one."


def make_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return f"{base or 'org'}-{secrets.token_hex(4)}"


def _check_strength(password: str, *personal: str) -> None:
    if is_guessable(password, *personal):
        raise AppError(422, "weak_password", "Choose a password that is harder to guess.")


async def _start_session(request: Request, response: Response, db: Database, settings: Settings, user_id: UUID) -> None:
    """Always a new token, so a token planted before sign-in is worthless."""
    token, address = new_token(), client_address(request)
    async with db.without_tenant() as c:
        await c.execute(
            text("SELECT app.open_session(:u, :h, CAST(:ip AS inet), :agent, :days)"),
            {
                "u": user_id,
                "h": token_hash(token),
                "ip": address if _is_address(address) else None,
                "agent": request.headers.get("user-agent", ""),
                "days": settings.session_days,
            },
        )
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=settings.session_days * 86_400,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.environment == "production",
    )


def _is_address(value: str) -> bool:
    try:
        ip_address(value)
    except ValueError:
        return False
    return True


@router.post("/auth/sign-up", status_code=201)
async def sign_up(
    body: SignUp, request: Request, response: Response, db: Db, settings: Config, limiter: Limiter
) -> Joined:
    if not settings.sign_up_enabled:
        raise AppError(403, "sign_up_closed", "New accounts need an invitation.")
    await limiter.check(limits.SIGN_UP, client_address(request))
    _check_strength(body.password, body.name, body.email, body.organization)
    hashed = await hash_password(body.password)
    try:
        async with db.without_tenant() as c:
            row = (
                await c.execute(
                    text("SELECT * FROM app.sign_up(:email, :name, :hash, :org, :slug)"),
                    {
                        "email": body.email,
                        "name": body.name,
                        "hash": hashed,
                        "org": body.organization,
                        "slug": make_slug(body.organization),
                    },
                )
            ).one()
    except IntegrityError as exc:
        if isinstance(exc.orig, UniqueViolation):
            raise AppError(409, "email_taken", "An account with this email already exists.") from None
        raise
    await _start_session(request, response, db, settings, row.user_id)
    return Joined(organization_id=row.org_id)


@router.post("/auth/sign-in", status_code=204)
async def sign_in(
    body: SignIn, request: Request, response: Response, db: Db, settings: Config, limiter: Limiter
) -> None:
    await limiter.check(limits.SIGN_IN_ADDRESS, client_address(request))
    await limiter.check(limits.SIGN_IN_ACCOUNT, body.email)
    async with db.without_tenant() as c:
        row = (await c.execute(text("SELECT * FROM app.credentials(:e)"), {"e": body.email})).first()
    # Outside the transaction: hashing takes long and must not hold a connection
    if not await verify_password(body.password, row.password_hash if row else None) or row is None:
        log.warning("sign-in refused")
        raise AppError(401, "wrong_credentials", "The email or password is not correct.")
    await _start_session(request, response, db, settings, row.user_id)


@router.post("/auth/sign-out", status_code=204)
async def sign_out(response: Response, person: SignedIn, db: Db, settings: Config) -> None:
    async with db.person(person.user_id) as c:
        await c.execute(text("UPDATE sessions SET revoked_at = now() WHERE id = :s"), {"s": person.session_id})
    response.delete_cookie(
        settings.session_cookie, path="/", secure=settings.environment == "production", httponly=True
    )


@router.get("/me")
async def me(person: SignedIn, db: Db) -> Me:
    async with db.person(person.user_id) as c:
        user = (
            await c.execute(text("SELECT id, name, email::text FROM users WHERE id = :u"), {"u": person.user_id})
        ).one()
        orgs = await c.execute(
            text(
                "SELECT o.id, o.name, m.role FROM memberships m JOIN organizations o ON o.id = m.org_id ORDER BY m.created_at, o.id"
            )
        )
        return Me(
            id=user.id, name=user.name, email=user.email, organizations=[OrganizationOut(**r._mapping) for r in orgs]
        )


@router.patch("/me", status_code=204)
async def rename(body: Rename, person: SignedIn, db: Db) -> None:
    async with db.person(person.user_id) as c:
        await c.execute(text("UPDATE users SET name = :n WHERE id = :u"), {"n": body.name, "u": person.user_id})


@router.post("/me/password", status_code=204)
async def change_password(body: ChangePassword, person: SignedIn, db: Db, limiter: Limiter) -> None:
    await limiter.check(limits.SIGN_IN_ACCOUNT, str(person.user_id))
    async with db.person(person.user_id) as c:
        stored, name, email = (
            await c.execute(
                text("SELECT app.my_password_hash(), name, email::text FROM users WHERE id = :u"), {"u": person.user_id}
            )
        ).one()
    if not await verify_password(body.current, stored):
        raise AppError(403, "wrong_credentials", "The current password is not correct.")
    _check_strength(body.new, name, email)
    hashed = await hash_password(body.new)
    async with db.person(person.user_id) as c:
        await c.execute(text("UPDATE users SET password_hash = :h WHERE id = :u"), {"h": hashed, "u": person.user_id})
        await c.execute(
            text("UPDATE sessions SET revoked_at = now() WHERE id <> :s AND revoked_at IS NULL"),
            {"s": person.session_id},
        )


@router.get("/me/sessions")
async def sessions(person: SignedIn, db: Db, settings: Config) -> list[SessionOut]:
    async with db.person(person.user_id) as c:
        rows = await c.execute(
            text(
                "SELECT id, id = :s AS current, user_agent, last_seen_at FROM sessions WHERE revoked_at IS NULL AND expires_at > now()"
                " AND last_seen_at > now() - make_interval(days => :idle) ORDER BY id = :s DESC, last_seen_at DESC LIMIT 50"
            ),
            {"s": person.session_id, "idle": settings.session_idle_days},
        )
        return [SessionOut(**r._mapping) for r in rows]


@router.delete("/me/sessions", status_code=204)
async def end_other_sessions(person: SignedIn, db: Db) -> None:
    async with db.person(person.user_id) as c:
        await c.execute(
            text("UPDATE sessions SET revoked_at = now() WHERE id <> :s AND revoked_at IS NULL"),
            {"s": person.session_id},
        )


@router.post("/invitations/preview")
async def preview_invitation(body: InvitationToken, request: Request, db: Db, limiter: Limiter) -> InvitationPreview:
    await limiter.check(limits.INVITATION_LOOKUP, client_address(request))
    async with db.without_tenant() as c:
        row = (await c.execute(text("SELECT * FROM app.invitation(:h)"), {"h": token_hash(body.token)})).first()
    if row is None:
        raise AppError(404, "invitation_invalid", INVALID_INVITATION)
    return InvitationPreview(organization=row.org_name, email=row.email, role=row.role, has_account=row.has_account)


@router.post("/invitations/accept")
async def accept_invitation(body: InvitationToken, person: SignedIn, db: Db) -> Joined:
    async with db.without_tenant() as c:
        org: UUID | None = (
            await c.execute(
                text("SELECT app.accept_invitation(:h, :u)"), {"h": token_hash(body.token), "u": person.user_id}
            )
        ).scalar()
    if org is None:
        raise AppError(404, "invitation_invalid", INVALID_INVITATION)
    return Joined(organization_id=org)


@router.post("/invitations/join", status_code=201)
async def join_as_new(
    body: JoinAsNew, request: Request, response: Response, db: Db, settings: Config, limiter: Limiter
) -> Joined:
    """A new account. The address comes from the invitation, never from the visitor."""
    await limiter.check(limits.SIGN_UP, client_address(request))
    _check_strength(body.password, body.name)
    hashed = await hash_password(body.password)
    try:
        async with db.without_tenant() as c:
            row = (
                await c.execute(
                    text("SELECT * FROM app.sign_up_invited(:t, :n, :p)"),
                    {"t": token_hash(body.token), "n": body.name, "p": hashed},
                )
            ).first()
    except IntegrityError as exc:
        if isinstance(exc.orig, UniqueViolation):
            raise AppError(409, "email_taken", "An account with this email already exists.") from None
        raise
    if row is None:
        raise AppError(404, "invitation_invalid", INVALID_INVITATION)
    await _start_session(request, response, db, settings, row.user_id)
    return Joined(organization_id=row.org_id)
