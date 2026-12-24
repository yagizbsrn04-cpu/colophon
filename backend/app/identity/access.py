"""Who is asking, and what may they do. Every product route depends on `require`."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import IntEnum
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import text

from app.core.database import Database, TenantContext
from app.core.errors import AppError
from app.core.ratelimit import GENERAL, RateLimiter
from app.core.security import token_hash
from app.core.settings import Settings

KEY_PREFIX = "clp_"
_SAFE = {"GET", "HEAD", "OPTIONS"}


class Role(IntEnum):
    viewer = 0
    editor = 1
    admin = 2
    owner = 3


RoleName = Literal["viewer", "editor", "admin", "owner"]


def get_db(request: Request) -> Database:
    db: Database = request.app.state.database
    return db


def get_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.limiter
    return limiter


def get_config(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


Db = Annotated[Database, Depends(get_db)]
Limiter = Annotated[RateLimiter, Depends(get_limiter)]
Config = Annotated[Settings, Depends(get_config)]


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def same_origin(request: Request, settings: Config) -> None:
    """Blocks other websites from acting with a visitor's cookie. Browsers always send Origin with these methods."""
    if request.method not in _SAFE and request.headers.get("origin") not in settings.public_origins:
        raise AppError(403, "wrong_origin", "This request did not come from the application.")


@dataclass(frozen=True, slots=True)
class Person:
    user_id: UUID
    session_id: UUID


@dataclass(frozen=True, slots=True)
class Access:
    context: TenantContext
    user_id: UUID
    role: Role
    via_key: bool


def _unauthenticated() -> AppError:
    return AppError(401, "unauthenticated", "Sign in to continue.")


async def signed_in(
    request: Request, db: Db, settings: Config, limiter: Limiter, _: Annotated[None, Depends(same_origin)]
) -> Person:
    token = request.cookies.get(settings.session_cookie)
    if not token or len(token) > 200:
        raise _unauthenticated()
    async with db.without_tenant() as c:
        row = (
            await c.execute(
                text("SELECT * FROM app.resolve_session(:h, :idle)"),
                {"h": token_hash(token), "idle": settings.session_idle_days},
            )
        ).first()
    if row is None:
        raise _unauthenticated()
    await limiter.check(GENERAL, str(row.user_id))
    return Person(row.user_id, row.session_id)


SignedIn = Annotated[Person, Depends(signed_in)]


async def _with_key(request: Request, db: Database, limiter: RateLimiter, org_id: UUID, key: str, reads: bool) -> UUID:
    async with db.without_tenant() as c:
        row = (await c.execute(text("SELECT * FROM app.resolve_key(:h)"), {"h": token_hash(key)})).first()
    if row is None:
        raise _unauthenticated()
    await limiter.check(GENERAL, str(row.key_id))
    if row.org_id != org_id:
        raise AppError(404, "not_found", "Not Found")
    if not reads and request.method not in _SAFE and "write" not in row.scopes:
        raise AppError(403, "forbidden", "This API key can only read.")
    user_id: UUID = row.user_id
    return user_id


def require(minimum: Role, *, people_only: bool = False, reads: bool = False) -> Callable[..., Awaitable[Access]]:
    """Membership of the organization in the path, with at least this role.

    A non-member gets 404, the same as for an organization that does not exist.
    `people_only` keeps API keys away from accounts and access rights.
    `reads` marks a POST that changes nothing, so a read-only key may use it.
    """

    async def dependency(request: Request, org_id: UUID, db: Db, settings: Config, limiter: Limiter) -> Access:
        header = request.headers.get("authorization", "")
        key = header.removeprefix("Bearer ") if header.startswith(f"Bearer {KEY_PREFIX}") else None
        if key:
            if people_only:
                raise AppError(403, "forbidden", "An API key cannot do this.")
            user_id = await _with_key(request, db, limiter, org_id, key, reads)
        else:
            await same_origin(request, settings)
            user_id = (await signed_in(request, db, settings, limiter, None)).user_id
        async with db.without_tenant() as c:
            member = (
                await c.execute(text("SELECT * FROM app.membership(:u, :o)"), {"u": user_id, "o": org_id})
            ).first()
        if member is None:
            raise AppError(404, "not_found", "Not Found")
        role = Role[member.role]
        if role < minimum:
            raise AppError(403, "forbidden", "Your role does not allow this.")
        return Access(TenantContext(org_id, user_id, tuple(member.team_ids)), user_id, role, key is not None)

    return dependency


Viewer = Annotated[Access, Depends(require(Role.viewer))]
Reader = Annotated[Access, Depends(require(Role.viewer, reads=True))]
Member = Annotated[Access, Depends(require(Role.viewer, people_only=True))]
Admin = Annotated[Access, Depends(require(Role.admin, people_only=True))]
