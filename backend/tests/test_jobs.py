import asyncio
from uuid import uuid4

import psycopg
import pytest
from conftest import Tenant
from sqlalchemy import text

from app.core.database import Database
from app.jobs.queue import Job, JobQueue, LeaseLost, enqueue

Pair = tuple[Tenant, Tenant]


@pytest.fixture
def kind() -> str:
    return f"test-{uuid4().hex}"


def state(admin: psycopg.Connection, job: Job) -> tuple[str, int]:
    return admin.execute("SELECT status, attempts FROM jobs WHERE id = %s", (job.id,)).fetchone()


async def add(db: Database, tenant: Tenant, kind: str, key: str = "1") -> bool:
    async with db.tenant(tenant.context("editor")) as c:
        return await enqueue(c, tenant.org, kind, key, {"n": key})


async def test_a_job_commits_or_vanishes_with_its_transaction(
    api_db: Database, worker_db: Database, tenants: Pair, kind: str
) -> None:
    with pytest.raises(KeyError):
        async with api_db.tenant(tenants[0].context("editor")) as c:
            await enqueue(c, tenants[0].org, kind, "1", {})
            raise KeyError
    assert await JobQueue(worker_db).claim([kind]) is None
    assert await add(api_db, tenants[0], kind)
    assert await JobQueue(worker_db).claim([kind]) is not None


async def test_same_key_is_queued_once_per_tenant(api_db: Database, tenants: Pair, kind: str) -> None:
    assert [await add(api_db, tenants[0], kind), await add(api_db, tenants[0], kind)] == [True, False]
    assert await add(api_db, tenants[1], kind)


async def test_concurrent_workers_never_share_a_job(
    api_db: Database, worker_db: Database, tenants: Pair, kind: str
) -> None:
    for i in range(200):
        await add(api_db, tenants[i % 2], kind, str(i))
    queue, claimed = JobQueue(worker_db), []

    async def work() -> None:
        while job := await queue.claim([kind]):
            claimed.append(job.id)

    await asyncio.gather(*(work() for _ in range(8)))
    assert len(claimed) == len(set(claimed)) == 200


async def test_result_and_completion_are_one_transaction(
    api_db: Database, worker_db: Database, admin: psycopg.Connection, tenants: Pair, kind: str
) -> None:
    await add(api_db, tenants[0], kind)
    queue = JobQueue(worker_db)
    job = await queue.claim([kind])
    assert job
    with pytest.raises(KeyError):
        async with worker_db.tenant(job.context) as c:
            await c.execute(text("INSERT INTO tags (org_id, name) VALUES (:o, :n)"), {"o": job.org_id, "n": kind})
            await queue.complete(c, job)
            raise KeyError
    assert state(admin, job)[0] == "running"
    assert admin.execute("SELECT count(*) FROM tags WHERE name = %s", (kind,)).fetchone()[0] == 0


async def test_dead_worker_loses_its_job_and_cannot_finish_it(
    api_db: Database, worker_db: Database, admin: psycopg.Connection, tenants: Pair, kind: str
) -> None:
    await add(api_db, tenants[0], kind)
    queue = JobQueue(worker_db)
    slow = await queue.claim([kind])
    assert slow
    admin.execute("UPDATE jobs SET lease_until = now() - interval '1 s' WHERE id = %s", (slow.id,))
    with pytest.raises(LeaseLost):
        await queue.renew(slow)
    assert await queue.recover() >= 1
    fresh = await queue.claim([kind])
    assert fresh and (fresh.id, fresh.attempt) == (slow.id, 2)
    async with worker_db.tenant(slow.context) as c:
        with pytest.raises(LeaseLost):
            await queue.complete(c, slow)
    async with worker_db.tenant(fresh.context) as c:
        await queue.complete(c, fresh)
    assert state(admin, fresh) == ("succeeded", 2)


async def test_failures_wait_longer_and_end_as_dead(
    api_db: Database, worker_db: Database, admin: psycopg.Connection, tenants: Pair, kind: str
) -> None:
    await add(api_db, tenants[0], kind)
    queue, waits = JobQueue(worker_db), []
    for _ in range(5):
        job = await queue.claim([kind])
        assert job
        await queue.fail(job, "boom")
        assert await queue.claim([kind]) is None
        waits.append(
            round(
                admin.execute(
                    "SELECT extract(epoch FROM run_after - now()) FROM jobs WHERE id = %s", (job.id,)
                ).fetchone()[0],
                -1,
            )
        )
        admin.execute("UPDATE jobs SET run_after = now() WHERE id = %s", (job.id,))
    assert waits[:4] == [30, 60, 120, 240]
    assert state(admin, job) == ("dead", 5)


async def test_a_permanent_failure_is_not_retried(
    api_db: Database, worker_db: Database, admin: psycopg.Connection, tenants: Pair, kind: str
) -> None:
    await add(api_db, tenants[0], kind)
    queue = JobQueue(worker_db)
    job = await queue.claim([kind])
    assert job
    await queue.fail(job, "damaged file", permanent=True)
    assert state(admin, job) == ("dead", 1)
