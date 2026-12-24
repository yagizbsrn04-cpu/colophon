"""Work of a person that takes minutes: research and evaluation.

It runs in the API process, because only that database role is held to what the person may read, and one piece at a time,
because the language model answers one question at a time. Every piece of work is a row with a lease, so a restart loses nothing.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.database import Database, TenantContext
from app.llm.client import ModelUnavailable

log = logging.getLogger("app.background")
LEASE, LOOK, ATTEMPTS = 30, 1.5, 5


class RunGone(Exception):
    """The run was stopped or deleted, or another process owns it now."""


class NoAccess(Exception):
    """The person has left the organization."""


@dataclass(frozen=True, slots=True)
class Run:
    id: UUID
    org_id: UUID
    user_id: UUID
    attempt: int


@dataclass(frozen=True, slots=True)
class Kind:
    table: str
    claim: str
    work: Callable[[Run], Awaitable[None]]


async def context_of(db: Database, run: Run) -> TenantContext:
    """Read again for every step: rights can change while a run waits or works."""
    async with db.without_tenant() as c:
        row = (
            await c.execute(text("SELECT * FROM app.membership(:u, :o)"), {"u": run.user_id, "o": run.org_id})
        ).first()
    if row is None:
        raise NoAccess
    return TenantContext(run.org_id, run.user_id, tuple(row.team_ids))


class Step:
    """A transaction that says what is being done, and fails if the run was stopped or is owned by another process."""

    def __init__(self, db: Database, table: str, run: Run, stage: str | None, current: int | None) -> None:
        self.db, self.table, self.run, self.stage, self.current = db, table, run, stage, current
        self.open: Any = None

    async def __aenter__(self) -> AsyncConnection:
        self.open = self.db.tenant(await context_of(self.db, self.run))
        c: AsyncConnection = await self.open.__aenter__()
        done = await c.execute(
            text(
                f"UPDATE {self.table} SET stage = :s, current = :n WHERE id = :r AND status = 'running' AND attempts = :a"  # noqa: S608 - a constant
            ),
            {"s": self.stage, "n": self.current, "r": self.run.id, "a": self.run.attempt},
        )
        if not done.rowcount:
            await self.open.__aexit__(None, None, None)
            raise RunGone
        return c

    async def __aexit__(self, *error: Any) -> None:
        await self.open.__aexit__(*error)


class BackgroundRunner:
    def __init__(self, app: FastAPI, kinds: list[Kind]) -> None:
        self.state, self.kinds = app.state, kinds
        self.db: Database = app.state.database

    async def run(self) -> None:
        while True:
            try:
                busy = await self.run_one()
            except Exception as exc:  # the database is away; keep trying
                log.error("background work cannot reach the database", extra={"error": type(exc).__name__})
                busy = False
            if not busy:
                self.state.work_waiting.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.state.work_waiting.wait(), 3)

    async def run_one(self) -> bool:
        if not await self.state.model.ready():
            return False
        for kind in self.kinds:
            async with self.db.without_tenant() as c:
                row = (await c.execute(text(f"SELECT * FROM app.{kind.claim}(:s)"), {"s": LEASE})).first()  # noqa: S608 - a constant
            if row:
                return await self._work(kind, Run(row.id, row.org_id, row.user_id, row.attempts))
        return False

    async def _work(self, kind: Kind, run: Run) -> bool:
        work = asyncio.ensure_future(kind.work(run))
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=LOOK)
                if not work.done() and not await self._renew(kind, run):
                    work.cancel()  # stopped or deleted: closing the connection stops the model too
            await work
        except asyncio.CancelledError:
            if work.cancelled():
                return True
            work.cancel()  # the process ends
            await asyncio.gather(work, return_exceptions=True)
            await asyncio.shield(self._leave(kind, run, "queued", None, uncount=True))
            raise
        except RunGone:
            pass
        except NoAccess:
            pass  # nobody is left who could read it, and without a membership it cannot be changed either
        except Exception as exc:
            away = isinstance(exc, ModelUnavailable)
            log.warning(
                "work interrupted", exc_info=None if away else exc, extra={"run_id": run.id, "table": kind.table}
            )
            last = run.attempt >= (ATTEMPTS if away else 2)
            await self._leave(kind, run, "failed" if last else "queued", "model_unavailable" if away else "internal")
            return not away  # wait a moment before the model is asked again
        return True

    async def _renew(self, kind: Kind, run: Run) -> bool:
        try:
            return await self._change(kind, run, "lease_until = now() + make_interval(secs => :lease)", lease=LEASE)
        except NoAccess:
            return False
        except Exception as exc:
            log.warning("could not renew a lease", extra={"error": type(exc).__name__})
            return True

    async def _leave(self, kind: Kind, run: Run, status: str, reason: str | None, *, uncount: bool = False) -> None:
        with contextlib.suppress(NoAccess):
            await self._change(
                kind,
                run,
                "status = :s, stop_reason = :w, stage = NULL, current = NULL, lease_until = NULL, attempts = attempts - :u,"
                " finished_at = CASE WHEN :s = 'failed' THEN now() END",
                s=status,
                w=reason,
                u=int(uncount),
            )

    async def _change(self, kind: Kind, run: Run, assignments: str, **values: object) -> bool:
        async with self.db.tenant(await context_of(self.db, run)) as c:
            done = await c.execute(
                text(
                    f"UPDATE {kind.table} SET {assignments}"  # noqa: S608 - constants of this module, never input
                    " WHERE id = :r AND status = 'running' AND attempts = :a"
                ),
                {"r": run.id, "a": run.attempt, **values},
            )
            return bool(done.rowcount)
