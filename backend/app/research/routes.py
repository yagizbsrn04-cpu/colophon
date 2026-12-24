from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text

from app.assistant.routes import CitationOut
from app.core.errors import AppError
from app.core.ratelimit import RESEARCH
from app.identity.access import Db, Limiter, Member
from app.identity.schemas import Input
from app.ingestion.language import SUPPORTED, detect_language

router = APIRouter(tags=["research"])
Status = Literal["queued", "running", "complete", "incomplete", "failed", "cancelled"]
LONG_ENOUGH = 30  # a shorter topic says too little about its language


class Topic(Input):
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    kb_id: UUID | None = None
    language: Annotated[
        str, Field(pattern="^(" + "|".join(SUPPORTED) + ")$", description="Language of the interface")
    ] = "en"


class ResearchOut(BaseModel):
    id: UUID
    topic: str
    title: str
    status: Status
    created_at: datetime


class SectionOut(BaseModel):
    id: UUID
    ordinal: int = Field(description="0 is the summary")
    question: str
    follow_up: bool = Field(description="Asked after the first answers were read")
    status: Literal["pending", "done", "missing"]
    content: str
    searches: list[str]
    passages: int = Field(description="Passages that were read for this section")
    citations: list[CitationOut]


class ResearchDetail(ResearchOut):
    stage: Literal["planning", "searching", "writing", "checking", "reviewing", "summarizing"] | None
    current: int | None = Field(description="Section that is being worked on")
    language: str
    model: str
    reason: str | None = Field(description="Why it ended early: time, internal or model_unavailable")
    finished_at: datetime | None
    sections: list[SectionOut]


_LIST = "id, question AS topic, title, status, created_at"


def _missing() -> AppError:
    return AppError(404, "not_found", "This research does not exist.")


@router.post("/orgs/{org_id}/research", status_code=201)
async def start_research(body: Topic, access: Member, db: Db, limiter: Limiter, request: Request) -> ResearchOut:
    """Starts in the background. Closing the page does not stop it."""
    await limiter.check(RESEARCH, str(access.user_id))
    language = (detect_language(body.topic) if len(body.topic) >= LONG_ENOUGH else None) or body.language
    async with db.tenant(access.context) as c:
        if (
            body.kb_id
            and not (await c.execute(text("SELECT 1 FROM knowledge_bases WHERE id = :k"), {"k": body.kb_id})).first()
        ):
            raise AppError(404, "not_found", "This knowledge base does not exist.")
        open_runs = await c.execute(text("SELECT count(*) FROM agent_runs WHERE status IN ('queued', 'running')"))
        if open_runs.scalar_one() >= 3:
            raise AppError(429, "too_many_requests", "Three of your topics are still waiting.", {"Retry-After": "60"})
        row = (
            await c.execute(
                text(
                    "INSERT INTO agent_runs (org_id, user_id, question, title, status, language, kb_id, model)"  # noqa: S608 - a constant
                    f" VALUES (:o, :u, :q, :t, 'queued', :l, :k, :m) RETURNING {_LIST}"
                ),
                {
                    "o": access.context.org_id, "u": access.user_id, "q": body.topic, "t": body.topic.split("\n")[0][:80],
                    "l": language, "k": body.kb_id, "m": request.app.state.model.name,
                },
            )
        ).one()  # fmt: skip
    request.app.state.work_waiting.set()
    return ResearchOut(**row._mapping)


@router.get("/orgs/{org_id}/research")
async def list_research(access: Member, db: Db) -> list[ResearchOut]:
    """The own research, newest first. Nobody else can read it, administrators included."""
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text(f"SELECT {_LIST} FROM agent_runs ORDER BY created_at DESC, id LIMIT 100")  # noqa: S608 - a constant
        )
        return [ResearchOut(**r._mapping) for r in rows]


@router.get("/orgs/{org_id}/research/{research_id}")
async def get_research(research_id: UUID, access: Member, db: Db) -> ResearchDetail:
    async with db.tenant(access.context) as c:
        run = (
            await c.execute(
                text(
                    f"SELECT {_LIST}, stage, current, language, model, stop_reason AS reason, finished_at FROM agent_runs WHERE id = :r"  # noqa: S608
                ),
                {"r": research_id},
            )
        ).first()
        if run is None:
            raise _missing()
        sections = (
            await c.execute(
                text(
                    "SELECT id, ordinal, question, follow_up, status, content, searches, passages FROM agent_sections WHERE run_id = :r ORDER BY ordinal"
                ),
                {"r": research_id},
            )
        ).all()
        cited = await c.execute(
            text(
                "SELECT x.section_id, x.marker, x.document_id, d.title, v.language, x.ordinal, x.page_from, x.page_to, x.quote, x.verdict, x.claim_start, x.claim_end"
                " FROM agent_citations x JOIN documents d ON d.id = x.document_id LEFT JOIN document_versions v ON v.id = d.current_version_id"
                " WHERE x.section_id = ANY (CAST(:ids AS uuid[])) ORDER BY x.marker"
            ),
            {"ids": [s.id for s in sections]},
        )
        by_section: dict[UUID, list[CitationOut]] = {}
        for r in cited:
            values = dict(r._mapping)
            by_section.setdefault(values.pop("section_id"), []).append(CitationOut(**values))
    return ResearchDetail(
        **run._mapping, sections=[SectionOut(**s._mapping, citations=by_section.get(s.id, [])) for s in sections]
    )


@router.post("/orgs/{org_id}/research/{research_id}/stop", status_code=204)
async def stop_research(research_id: UUID, access: Member, db: Db) -> None:
    """Keeps the sections that are finished. Changes nothing if the research has ended already."""
    async with db.tenant(access.context) as c:
        if not (await c.execute(text("SELECT 1 FROM agent_runs WHERE id = :r"), {"r": research_id})).first():
            raise _missing()
        await c.execute(
            text(
                "UPDATE agent_runs SET status = 'cancelled', stage = NULL, current = NULL, lease_until = NULL, finished_at = now()"
                " WHERE id = :r AND status IN ('queued', 'running')"
            ),
            {"r": research_id},
        )


@router.post("/orgs/{org_id}/research/{research_id}/continue", status_code=204)
async def continue_research(research_id: UUID, access: Member, db: Db, limiter: Limiter, request: Request) -> None:
    """Takes up research that was stopped, failed or ran out of time. Finished sections stay."""
    await limiter.check(RESEARCH, str(access.user_id))
    async with db.tenant(access.context) as c:
        if not (await c.execute(text("SELECT 1 FROM agent_runs WHERE id = :r"), {"r": research_id})).first():
            raise _missing()
        await c.execute(
            text(
                "UPDATE agent_runs SET status = 'queued', stop_reason = NULL, finished_at = NULL"
                " WHERE id = :r AND status IN ('cancelled', 'failed', 'incomplete')"
            ),
            {"r": research_id},
        )
    request.app.state.work_waiting.set()


@router.delete("/orgs/{org_id}/research/{research_id}", status_code=204)
async def delete_research(research_id: UUID, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        done = await c.execute(text("DELETE FROM agent_runs WHERE id = :r"), {"r": research_id})
        if not done.rowcount:
            raise _missing()
