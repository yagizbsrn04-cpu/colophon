"""The only way to reach the database. Tenant context is set per transaction and ends with it."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from .settings import Settings


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Built only from a verified session or a claimed job, never from request input."""

    org_id: UUID
    user_id: UUID | None = None
    team_ids: tuple[UUID, ...] = field(default=())

    @property
    def principals(self) -> list[UUID]:
        return [self.org_id, *([self.user_id] if self.user_id else []), *self.team_ids]


class UnsafeDatabaseRole(RuntimeError):
    """The configured role could ignore row-level security."""


_SET_CONTEXT = text(
    "SELECT set_config('app.org_id', :org, true), set_config('app.user_id', :user, true),"
    " set_config('app.principals', :principals, true)"
)
_ROLE_CHECK = text(
    "SELECT current_user, r.rolsuper OR r.rolbypassrls,"
    " EXISTS (SELECT 1 FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'"
    "         AND pg_has_role(current_user, c.relowner, 'MEMBER'))"
    " FROM pg_roles r WHERE r.rolname = current_user"
)


class Database:
    def __init__(self, settings: Settings) -> None:
        self._engine = create_async_engine(
            settings.database_url.get_secret_value(),
            pool_size=settings.database_pool_size,
            max_overflow=0,  # a hard ceiling, so many API processes cannot exhaust the server
            pool_timeout=settings.database_pool_wait_seconds,
            pool_pre_ping=True,
            pool_recycle=1800,
            hide_parameters=True,  # values never reach error messages or logs
            connect_args={
                "connect_timeout": 5,
                "options": f"-c statement_timeout={settings.statement_timeout_ms}"
                " -c idle_in_transaction_session_timeout=60000"
                " -c jit=off",  # compiling costs more time than our short queries take
            },
        )

    @asynccontextmanager
    async def tenant(self, context: TenantContext) -> AsyncIterator[AsyncConnection]:
        """One transaction that can see only what this context may see."""
        async with self._open(str(context.org_id), str(context.user_id or ""), context.principals) as connection:
            yield connection

    @asynccontextmanager
    async def person(self, user_id: UUID) -> AsyncIterator[AsyncConnection]:
        """A signed-in person outside any organization: the own account, sessions and memberships."""
        async with self._open("", str(user_id), []) as connection:
            yield connection

    @asynccontextmanager
    async def _open(self, org: str, user: str, principals: list[UUID]) -> AsyncIterator[AsyncConnection]:
        async with self._engine.begin() as connection:
            values = {"org": org, "user": user, "principals": "{" + ",".join(map(str, principals)) + "}"}
            await connection.execute(_SET_CONTEXT, values)
            yield connection

    @asynccontextmanager
    async def without_tenant(self) -> AsyncIterator[AsyncConnection]:
        """For health checks and the few functions that run before a tenant is known. Tenant tables read as empty."""
        async with self._engine.begin() as connection:
            yield connection

    async def verify_role(self) -> None:
        async with self.without_tenant() as connection:
            name, bypasses, owns = (await connection.execute(_ROLE_CHECK)).one()
        if bypasses or owns:
            raise UnsafeDatabaseRole(f"Role {name!r} can bypass row-level security. Connect as app_api or app_worker.")

    async def close(self) -> None:
        await self._engine.dispose()
