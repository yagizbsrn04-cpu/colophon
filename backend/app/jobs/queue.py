"""Durable background jobs in PostgreSQL.

A job commits with the change that needs it, and a dead worker costs only time.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.database import Database, TenantContext


@dataclass(frozen=True, slots=True)
class Job:
    id: UUID
    org_id: UUID
    kind: str
    payload: dict[str, Any]
    attempt: int

    @property
    def context(self) -> TenantContext:
        """A worker sees exactly one tenant: the one that owns the job."""
        return TenantContext(org_id=self.org_id)


class LeaseLost(Exception):
    """Another worker owns the job now. The caller must drop its result."""


async def enqueue(connection: AsyncConnection, org_id: UUID, kind: str, key: str, payload: dict[str, Any]) -> bool:
    """Adds a job inside the caller's transaction. Returns False if a job with this key exists."""
    row = await connection.execute(
        text(
            "INSERT INTO jobs (org_id, kind, idempotency_key, payload)"
            " VALUES (:org, :kind, :key, CAST(:payload AS jsonb))"
            " ON CONFLICT (org_id, kind, idempotency_key) DO NOTHING RETURNING id"
        ),
        {"org": org_id, "kind": kind, "key": key, "payload": json.dumps(payload)},
    )
    return row.first() is not None


class JobQueue:
    """Used by the worker, which connects as app_worker."""

    def __init__(self, database: Database, lease_seconds: int = 60) -> None:
        self._db, self._lease = database, lease_seconds

    async def claim(self, kinds: Sequence[str]) -> Job | None:
        async with self._db.without_tenant() as connection:
            row = (
                await connection.execute(
                    text("SELECT id, org_id, kind, payload, attempts FROM app.claim_job(:kinds, :lease)"),
                    {"kinds": list(kinds), "lease": self._lease},
                )
            ).first()
        return Job(row.id, row.org_id, row.kind, row.payload, row.attempts) if row else None

    async def recover(self) -> int:
        """Returns jobs of dead workers to the queue. Safe to run from several processes."""
        async with self._db.without_tenant() as connection:
            return int((await connection.execute(text("SELECT app.recover_jobs()"))).scalar_one())

    async def renew(self, job: Job) -> None:
        async with self._db.tenant(job.context) as connection:
            await self._change(
                connection, job, "lease_until = now() + make_interval(secs => :lease)", lease=self._lease
            )

    async def complete(self, connection: AsyncConnection, job: Job) -> None:
        """Runs in the transaction that stores the job's result, so both happen or neither does."""
        await self._change(connection, job, "status = 'succeeded', lease_until = NULL, last_error = NULL")

    async def fail(self, job: Job, error: str, *, permanent: bool = False) -> None:
        """Waits 30 s, 1, 2, 4 minutes between attempts, then parks the job as dead."""
        async with self._db.tenant(job.context) as connection:
            await self._change(
                connection,
                job,
                "status = CASE WHEN :permanent OR attempts >= max_attempts THEN 'dead' ELSE 'pending' END,"
                " lease_until = NULL, last_error = :error,"
                " run_after = now() + make_interval(secs => 30 * 2 ^ (attempts - 1))",
                permanent=permanent,
                error=error[:2000],
            )

    @staticmethod
    async def _change(connection: AsyncConnection, job: Job, assignments: str, **values: Any) -> None:
        # The attempt number fences off a worker that was slow, lost its lease and then came back.
        result = await connection.execute(
            text(
                f"UPDATE jobs SET {assignments}"  # noqa: S608 - assignments are the constants above, never input
                " WHERE id = :id AND status = 'running' AND attempts = :attempt AND lease_until > now()"
            ),
            {"id": job.id, "attempt": job.attempt, **values},
        )
        if result.rowcount != 1:
            raise LeaseLost(str(job.id))
