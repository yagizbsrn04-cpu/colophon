"""What an administrator needs to know about the running system: is everything there, how much is used, what was given up."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.identity.access import Admin, Db
from app.version import VERSION

router = APIRouter(tags=["administration"])


class GivenUp(BaseModel):
    kind: str
    count: int


class SystemOut(BaseModel):
    version: str
    search_model: str
    search_ready: bool
    answer_model: str
    answer_ready: bool
    worker: Literal["idle", "working", "late"] = Field(
        description="late: work has been waiting for more than two minutes"
    )
    waiting: int
    given_up: list[GivenUp]
    documents: int
    bytes: int
    passages: int
    members: int
    questions: int = Field(description="Questions and research of the last 30 days")
    tokens: int = Field(description="Read and written by the answer model in the last 30 days")


@router.get("/orgs/{org_id}/system")
async def get_system(access: Admin, db: Db, request: Request) -> SystemOut:
    state = request.app.state
    async with db.tenant(access.context) as c:
        jobs = (
            await c.execute(
                text(
                    "SELECT count(*) FILTER (WHERE status = 'pending') AS waiting, count(*) FILTER (WHERE status = 'running') AS running,"
                    " coalesce(bool_or(status = 'pending' AND attempts = 0 AND run_after < now() - interval '2 minutes'), false) AS late FROM jobs WHERE status IN ('pending', 'running')"
                )
            )
        ).one()
        given_up = await c.execute(
            text("SELECT kind, count(*) AS count FROM jobs WHERE status = 'dead' GROUP BY kind ORDER BY kind")
        )
        listed = [GivenUp(**r._mapping) for r in given_up]
        usage = (await c.execute(text("SELECT * FROM app.usage()"))).one()
        members = (await c.execute(text("SELECT count(*) FROM memberships"))).scalar_one()
        month = (
            await c.execute(
                text(
                    "SELECT count(*) AS calls, coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)), 0) AS tokens FROM llm_calls WHERE created_at > now() - interval '30 days'"
                )
            )
        ).one()
    return SystemOut(
        version=VERSION, search_model=state.embedder.model.key, search_ready=await state.embedder.ready(),
        answer_model=state.model.name, answer_ready=await state.model.ready(),
        worker="late" if jobs.late and not jobs.running else "working" if jobs.running or jobs.waiting else "idle",
        waiting=jobs.waiting, given_up=listed, documents=usage.documents, bytes=usage.bytes, passages=usage.passages,
        members=members, questions=month.calls, tokens=month.tokens,
    )  # fmt: skip


@router.post("/orgs/{org_id}/system/retry", status_code=204)
async def retry(access: Admin, db: Db) -> None:
    """Gives work that failed five times another chance, for example after a service was away."""
    async with db.tenant(access.context) as c:
        await c.execute(text("SELECT app.retry_jobs()"))
