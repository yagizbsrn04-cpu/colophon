import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text

from app.core.ratelimit import SEARCH
from app.identity.access import Db, Limiter, Reader
from app.identity.schemas import Input

from .search import search

router = APIRouter(tags=["search"])
EXCERPT = 420


class SearchQuery(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    kb_id: UUID | None = None
    document_id: UUID | None = None
    limit: Annotated[int, Field(ge=1, le=50)] = 10


class Result(BaseModel):
    document_id: UUID
    kb_id: UUID
    title: str
    language: str | None
    ordinal: int = Field(description="Position of the passage in its document")
    heading_path: list[str]
    page_from: int | None
    page_to: int | None
    excerpt: str
    marks: list[tuple[int, int]] = Field(description="Where words of the query stand in the excerpt")
    match: Literal["words", "meaning", "both"]
    weak: bool = Field(description="Only loosely related to the question. Weak passages come after all others.")


class SearchResults(BaseModel):
    results: list[Result]
    meaning: bool = Field(description="False while the language model is not available: only words were compared.")
    waiting: int = Field(description="Documents that can be found by their words, but not by their meaning yet")


def excerpt(content: str, found: list[tuple[int, int]]) -> tuple[str, list[tuple[int, int]]]:
    """The part of a passage with the most words of the query."""
    if len(content) <= EXCERPT:
        return content, found
    starts = [max(0, a - 60) for a, _ in found] or [0]
    best = max(starts, key=lambda s: (sum(s <= a and b <= s + EXCERPT for a, b in found), -s))
    start = 0 if best == 0 else content.find(" ", best, best + 40) + 1 or best
    end = min(len(content), start + EXCERPT)
    if end < len(content):
        end = max(content.rfind(" ", start + EXCERPT - 60, end), 0) or end
    before, after = "… " if start else "", " …" if end < len(content) else ""
    moved = [(a - start + len(before), b - start + len(before)) for a, b in found if a >= start and b <= end]
    return before + content[start:end] + after, moved


@router.post("/orgs/{org_id}/search")
async def search_documents(
    body: SearchQuery, access: Reader, db: Db, limiter: Limiter, request: Request
) -> SearchResults:
    """Finds passages by their words and by their meaning, in every language, among the documents this person can read."""
    await limiter.check(SEARCH, str(access.user_id))
    found = await search(
        db,
        request.app.state.embedder,
        access.context,
        body.query,
        kb=body.kb_id,
        document=body.document_id,
        limit=body.limit,
    )
    results = []
    for hit in found.hits:
        p = found.passages[hit.chunk_id]
        short, places = excerpt(p.content, found.marks[hit.chunk_id])
        match: Literal["words", "meaning", "both"] = (
            "both" if hit.by_words and hit.by_meaning else "words" if hit.by_words else "meaning"
        )
        results.append(
            Result(
                document_id=p.document_id, kb_id=p.kb_id, title=p.title, language=p.language, ordinal=p.ordinal, heading_path=p.heading_path,
                page_from=p.page_from, page_to=p.page_to, excerpt=short, marks=places, match=match, weak=hit.weak,
            )
        )  # fmt: skip
    async with db.tenant(access.context) as c:  # for the analytics of the organization; the question itself is not kept
        await c.execute(
            text(
                "INSERT INTO query_events (org_id, user_id, kind, stage_ms, result_count) VALUES (:o, :u, 'search', CAST(:s AS jsonb), :n)"
            ),
            {"o": access.context.org_id, "u": access.user_id, "s": json.dumps(found.stages), "n": len(results)},
        )
    return SearchResults(results=results, meaning=found.meaning, waiting=found.waiting)
