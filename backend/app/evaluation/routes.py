from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import text

from app.core.errors import AppError
from app.core.ratelimit import MEASURE
from app.identity.access import Access, Db, Limiter, Member
from app.identity.schemas import Input
from app.ingestion.language import SUPPORTED
from app.version import VERSION

from .service import QUESTIONS

router = APIRouter(tags=["evaluation"])
MOST = 100
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Language = Annotated[str, Field(pattern="^(" + "|".join(SUPPORTED) + ")$", description="Language of the interface")]
Verdict = Literal["correct", "partial", "wrong"]


class CaseIn(Input):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
    kind: Literal["answer", "none"] = Field(description="none: the documents do not answer it")
    expected: Text = ""

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if (self.kind == "answer") != bool(self.expected):
            raise ValueError("Give the expected answer, or say that there is none.")
        return self


class LanguageIn(Input):
    language: Language = "en"


class CaseOut(BaseModel):
    id: UUID
    kind: Literal["answer", "none"]
    question: str
    expected: str
    generated: bool
    document_id: UUID | None
    document: str | None
    page_from: int | None


class Figures(BaseModel):
    found: tuple[int, int] = Field(description="Right passage among those the model reads, of how many")
    first: tuple[int, int] = Field(description="Right passage in the first place")
    correct: tuple[int, int]
    partial: int
    refused: tuple[int, int] = Field(description="Questions without an answer that got none")
    supported: tuple[int, int] = Field(description="Sentences their source proves, of all that were checked")
    seconds: float | None = Field(description="Median time of an answer")


class RunOut(BaseModel):
    id: UUID
    kind: Literal["questions", "measure"]
    status: Literal["queued", "running", "complete", "failed", "cancelled"]
    current: int | None
    total: int
    created_at: datetime
    version: str
    model: str
    search_model: str
    reason: str | None
    figures: Figures | None


class EvaluationOut(BaseModel):
    cases: list[CaseOut]
    runs: list[RunOut] = Field(description="Newest first")


class ResultOut(BaseModel):
    case_id: UUID
    place: int | None
    answer: str
    found: bool
    verdict: Verdict | None
    claims: int
    supported: int
    latency_ms: int


_RUN = "id, kind, status, current, total, created_at, version, model, search_model, stop_reason AS reason, figures"


def _run(row: Any) -> RunOut:
    values = dict(row._mapping)
    if values["kind"] == "questions":
        values["figures"] = None
    return RunOut(**values)


@router.get("/orgs/{org_id}/evaluation")
async def get_evaluation(access: Member, db: Db) -> EvaluationOut:
    """The own questions and measurements. Nobody else can see them: they contain text from documents."""
    async with db.tenant(access.context) as c:
        cases = await c.execute(
            text(
                "SELECT e.id, e.kind, e.question, e.expected, e.generated_by IS NOT NULL AS generated, e.document_id, d.title AS document, e.page_from"
                " FROM eval_cases e LEFT JOIN documents d ON d.id = e.document_id ORDER BY e.created_at, e.id"
            )
        )
        listed = [CaseOut(**r._mapping) for r in cases]
        runs = await c.execute(text(f"SELECT {_RUN} FROM eval_runs ORDER BY created_at DESC, id LIMIT 30"))  # noqa: S608 - a constant
        return EvaluationOut(cases=listed, runs=[_run(r) for r in runs])


@router.get("/orgs/{org_id}/evaluation/runs/{run_id}")
async def get_results(run_id: UUID, access: Member, db: Db) -> list[ResultOut]:
    async with db.tenant(access.context) as c:
        if not (await c.execute(text("SELECT 1 FROM eval_runs WHERE id = :r"), {"r": run_id})).first():
            raise AppError(404, "not_found", "This measurement does not exist.")
        rows = await c.execute(
            text(
                "SELECT case_id, place, answer, found, verdict, claims, supported, latency_ms FROM eval_results WHERE run_id = :r"
            ),
            {"r": run_id},
        )
        return [ResultOut(**r._mapping) for r in rows]


@router.post("/orgs/{org_id}/evaluation/cases", status_code=201)
async def add_case(body: CaseIn, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        if (await c.execute(text("SELECT count(*) FROM eval_cases"))).scalar_one() >= MOST:
            raise AppError(409, "too_many_questions", f"At most {MOST} questions.")
        await c.execute(
            text("INSERT INTO eval_cases (org_id, user_id, kind, question, expected) VALUES (:o, :u, :k, :q, :e)"),
            {"o": access.context.org_id, "u": access.user_id, "k": body.kind, "q": body.question, "e": body.expected},
        )


@router.delete("/orgs/{org_id}/evaluation/cases/{case_id}", status_code=204)
async def delete_case(case_id: UUID, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        if not (await c.execute(text("DELETE FROM eval_cases WHERE id = :c"), {"c": case_id})).rowcount:
            raise AppError(404, "not_found", "This question does not exist.")


async def _start(kind: str, language: str, access: Access, db: Db, limiter: Limiter, request: Request) -> RunOut:
    await limiter.check(MEASURE, str(access.user_id))
    state = request.app.state
    async with db.tenant(access.context) as c:
        # Two clicks at the same moment must not start two runs
        await c.execute(text("SELECT pg_advisory_xact_lock(hashtext(:u))"), {"u": f"eval:{access.user_id}"})
        if (await c.execute(text("SELECT 1 FROM eval_runs WHERE status IN ('queued', 'running')"))).first():
            raise AppError(409, "already_running", "A measurement is running.")
        cases = (await c.execute(text("SELECT count(*) FROM eval_cases"))).scalar_one()
        if kind == "measure" and not cases:
            raise AppError(409, "no_questions", "There are no questions yet.")
        if kind == "questions" and cases + QUESTIONS > MOST:
            raise AppError(409, "too_many_questions", f"At most {MOST} questions.")
        row = (
            await c.execute(
                text(
                    "INSERT INTO eval_runs (org_id, user_id, kind, status, total, language, model, search_model, version)"  # noqa: S608 - a constant
                    f" VALUES (:o, :u, :k, 'queued', :n, :l, :m, :s, :v) RETURNING {_RUN}"
                ),
                {
                    "o": access.context.org_id, "u": access.user_id, "k": kind, "n": cases if kind == "measure" else QUESTIONS,
                    "l": language, "m": state.model.name, "s": state.embedder.model.key, "v": VERSION,
                },
            )
        ).one()  # fmt: skip
    state.work_waiting.set()
    return _run(row)


@router.post("/orgs/{org_id}/evaluation/questions", status_code=201)
async def prepare_questions(body: LanguageIn, access: Member, db: Db, limiter: Limiter, request: Request) -> RunOut:
    """Lets the model write questions from the documents this person can read. Runs in the background."""
    return await _start("questions", body.language, access, db, limiter, request)


@router.post("/orgs/{org_id}/evaluation/runs", status_code=201)
async def start_measurement(body: LanguageIn, access: Member, db: Db, limiter: Limiter, request: Request) -> RunOut:
    """Asks every question through the normal search and answer path. Runs in the background."""
    return await _start("measure", body.language, access, db, limiter, request)


@router.post("/orgs/{org_id}/evaluation/runs/{run_id}/stop", status_code=204)
async def stop_measurement(run_id: UUID, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        if not (await c.execute(text("SELECT 1 FROM eval_runs WHERE id = :r"), {"r": run_id})).first():
            raise AppError(404, "not_found", "This measurement does not exist.")
        await c.execute(
            text(
                "UPDATE eval_runs SET status = 'cancelled', stage = NULL, lease_until = NULL, finished_at = now() WHERE id = :r AND status IN ('queued', 'running')"
            ),
            {"r": run_id},
        )
