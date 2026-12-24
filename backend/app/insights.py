"""Figures for the home screen. Only counts and times: whose question it was and what it said stays private."""

import zoneinfo
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.errors import AppError
from app.identity.access import Db, Member, Role

router = APIRouter(tags=["insights"])
DAYS = 14


class Day(BaseModel):
    date: date
    value: int


class Failed(BaseModel):
    id: UUID
    title: str
    error: str | None


class OverviewOut(BaseModel):
    scope: Literal["organization", "own"] = Field(description="Administrators see the organization, others themselves")
    questions: list[Day] = Field(description="Answered questions per day, the last 14 days")
    unanswered: int = Field(description="Questions the documents did not answer")
    claims: int = Field(description="Sentences that were compared with their source")
    supported: int
    seconds: float | None = Field(description="Median time from question to checked answer")
    ready: int
    processing: int
    failed: int
    waiting_for_meaning: int = Field(description="Documents that can be found by their words only for now")
    failures: list[Failed] = Field(description="The latest documents that could not be read")


@router.get("/orgs/{org_id}/overview")
async def get_overview(
    access: Member, db: Db, timezone: Annotated[str, Query(max_length=60, description="IANA name")] = "UTC"
) -> OverviewOut:
    if timezone not in zoneinfo.available_timezones():
        raise AppError(422, "invalid", "Unknown time zone.")
    whole = access.role >= Role.admin
    values = {"tz": timezone, "days": DAYS - 1, "user": None if whole else access.user_id}
    mine = "e.kind = 'answer' AND (CAST(:user AS uuid) IS NULL OR e.user_id = :user)"
    since = (
        "e.created_at >= (date_trunc('day', now() AT TIME ZONE :tz) - make_interval(days => :days)) AT TIME ZONE :tz"
    )
    async with db.tenant(access.context) as c:
        days = await c.execute(
            text(
                "SELECT CAST(d AS date) AS date, count(e.id) AS value"  # noqa: S608 - constants
                " FROM generate_series(date_trunc('day', now() AT TIME ZONE :tz) - make_interval(days => :days), date_trunc('day', now() AT TIME ZONE :tz), interval '1 day') d"
                f" LEFT JOIN query_events e ON {mine} AND {since} AND date_trunc('day', e.created_at AT TIME ZONE :tz) = d GROUP BY d ORDER BY d"
            ),
            values,
        )
        questions = [Day(date=r.date, value=r.value) for r in days]
        total = (
            await c.execute(
                text(
                    "SELECT count(*) FILTER (WHERE NOT e.found) AS unanswered, coalesce(sum(e.claims), 0) AS claims, coalesce(sum(e.supported), 0) AS supported,"  # noqa: S608 - constants
                    " percentile_cont(0.5) WITHIN GROUP (ORDER BY CAST(e.stage_ms ->> 'total' AS float8)) FILTER (WHERE e.error IS NULL AND e.found) / 1000 AS seconds"
                    f" FROM query_events e WHERE {mine} AND {since}"
                ),
                {"tz": timezone, "days": DAYS - 1, "user": values["user"]},
            )
        ).one()
        documents = (
            await c.execute(
                text(
                    "SELECT count(*) FILTER (WHERE v.status = 'ready') AS ready, count(*) FILTER (WHERE v.status = 'failed') AS failed,"
                    " count(*) FILTER (WHERE v.status NOT IN ('ready', 'failed')) AS processing,"
                    " count(*) FILTER (WHERE v.status = 'ready' AND v.passages > 0 AND v.embedded_by IS NULL) AS waiting"
                    " FROM documents d JOIN LATERAL (SELECT * FROM document_versions v WHERE v.document_id = d.id ORDER BY v.version DESC LIMIT 1) v ON true"
                    " WHERE d.archived_at IS NULL"
                )
            )
        ).one()
        failures = await c.execute(
            text(
                "SELECT d.id, d.title, v.error FROM documents d JOIN LATERAL (SELECT * FROM document_versions v WHERE v.document_id = d.id ORDER BY v.version DESC LIMIT 1) v ON true"
                " WHERE d.archived_at IS NULL AND v.status = 'failed' ORDER BY v.created_at DESC LIMIT 5"
            )
        )
        return OverviewOut(
            scope="organization" if whole else "own",
            questions=questions,
            unanswered=total.unanswered,
            claims=total.claims,
            supported=total.supported,
            seconds=None if total.seconds is None else round(total.seconds, 1),
            ready=documents.ready,
            processing=documents.processing,
            failed=documents.failed,
            waiting_for_meaning=documents.waiting,
            failures=[Failed(**r._mapping) for r in failures],
        )
