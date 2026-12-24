import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.core.ratelimit import ASK
from app.identity.access import Access, Db, Limiter, Member
from app.identity.schemas import Input
from app.ingestion.language import SUPPORTED

from .service import Answer, Assistant, store_answer

router = APIRouter(tags=["assistant"])
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class AssistantState(BaseModel):
    state: Literal["ready", "downloading", "loading"]
    percent: int | None = Field(description="Share of the model that is downloaded")
    model: str


class CitationOut(BaseModel):
    marker: int
    document_id: UUID
    title: str
    language: str | None
    ordinal: int | None
    page_from: int | None
    page_to: int | None
    quote: str
    verdict: Literal["supported", "partial", "unsupported", "unchecked"]
    claim_start: int = Field(description="First character of the claim in the answer")
    claim_end: int


class MessageOut(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    status: Literal["streaming", "complete", "stopped", "failed"]
    found: bool = Field(description="False if the documents do not answer the question")
    model: str | None
    created_at: datetime
    citations: list[CitationOut]


class ConversationOut(BaseModel):
    id: UUID
    title: str
    updated_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ConversationPatch(Input):
    title: Title


class Question(Input):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    conversation_id: UUID | None = None
    kb_id: UUID | None = None
    language: Annotated[
        str, Field(pattern="^(" + "|".join(SUPPORTED) + ")$", description="Language of the interface")
    ] = "en"


def _missing() -> AppError:
    return AppError(404, "not_found", "This conversation does not exist.")


@router.get("/orgs/{org_id}/assistant")
async def assistant_state(access: Member, request: Request) -> AssistantState:
    model, embedder = request.app.state.model, request.app.state.embedder
    if await model.ready():
        return AssistantState(state="ready", percent=100, model=model.name)
    await embedder.ready()
    percent = embedder.chat_percent
    return AssistantState(
        state="loading" if percent in (None, 100) else "downloading", percent=percent, model=model.name
    )


@router.get("/orgs/{org_id}/conversations")
async def list_conversations(access: Member, db: Db) -> list[ConversationOut]:
    """The own conversations, newest first. Nobody else can read them, administrators included."""
    async with db.tenant(access.context) as c:
        rows = await c.execute(
            text("SELECT id, title, updated_at FROM conversations ORDER BY updated_at DESC, id LIMIT 100")
        )
        return [ConversationOut(**r._mapping) for r in rows]


async def _messages(c: AsyncConnection, conversation: UUID) -> list[MessageOut]:
    rows = (
        await c.execute(
            text(
                "SELECT id, role, content, status, found, model, created_at FROM messages WHERE conversation_id = :c ORDER BY created_at, role DESC"
            ),
            {"c": conversation},
        )
    ).all()
    cited = await c.execute(
        text(
            "SELECT m.message_id, m.marker, m.document_id, d.title, v.language, m.ordinal, m.page_from, m.page_to, m.quote, m.verdict, m.claim_start, m.claim_end"
            " FROM message_citations m JOIN documents d ON d.id = m.document_id LEFT JOIN document_versions v ON v.id = d.current_version_id"
            " WHERE m.message_id = ANY (CAST(:ids AS uuid[])) ORDER BY m.marker"
        ),
        {"ids": [r.id for r in rows]},
    )
    by_message: dict[UUID, list[CitationOut]] = {}
    for r in cited:
        values = dict(r._mapping)
        by_message.setdefault(values.pop("message_id"), []).append(CitationOut(**values))
    return [MessageOut(**r._mapping, citations=by_message.get(r.id, [])) for r in rows]


@router.get("/orgs/{org_id}/conversations/{conversation_id}")
async def get_conversation(conversation_id: UUID, access: Member, db: Db) -> ConversationDetail:
    async with db.tenant(access.context) as c:
        row = (
            await c.execute(
                text("SELECT id, title, updated_at FROM conversations WHERE id = :c"), {"c": conversation_id}
            )
        ).first()
        if row is None:
            raise _missing()
        return ConversationDetail(**row._mapping, messages=await _messages(c, conversation_id))


@router.patch("/orgs/{org_id}/conversations/{conversation_id}", status_code=204)
async def rename_conversation(conversation_id: UUID, body: ConversationPatch, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        done = await c.execute(
            text("UPDATE conversations SET title = :t WHERE id = :c"), {"t": body.title, "c": conversation_id}
        )
        if not done.rowcount:
            raise _missing()


@router.delete("/orgs/{org_id}/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: UUID, access: Member, db: Db) -> None:
    async with db.tenant(access.context) as c:
        done = await c.execute(text("DELETE FROM conversations WHERE id = :c"), {"c": conversation_id})
        if not done.rowcount:
            raise _missing()


async def _begin(db: Db, access: Access, body: Question, model: str) -> tuple[UUID, UUID, list[tuple[str, str]]]:
    async with db.tenant(access.context) as c:
        history: list[tuple[str, str]] = []
        if body.conversation_id:
            row = (
                await c.execute(
                    text("SELECT id FROM conversations WHERE id = :c FOR UPDATE"), {"c": body.conversation_id}
                )
            ).first()
            if row is None:
                raise _missing()
            conversation = row.id
            await c.execute(text("UPDATE conversations SET updated_at = now() WHERE id = :c"), {"c": conversation})
            rows = await c.execute(
                text(
                    "SELECT role, content FROM messages WHERE conversation_id = :c AND content <> '' ORDER BY created_at DESC, role LIMIT 4"
                ),
                {"c": conversation},
            )
            history = [(r.role, r.content) for r in rows][::-1]
        else:
            title = body.question.split("\n")[0][:80]
            conversation = (
                await c.execute(
                    text(
                        "INSERT INTO conversations (org_id, workspace_id, user_id, title) SELECT :o, id, :u, :t FROM workspaces ORDER BY id LIMIT 1 RETURNING id"
                    ),
                    {"o": access.context.org_id, "u": access.user_id, "t": title},
                )
            ).scalar_one()
        insert = text(
            "INSERT INTO messages (org_id, conversation_id, role, content, status, model, created_at)"
            " VALUES (:o, :c, :r, :t, :s, :m, clock_timestamp()) RETURNING id"
        )
        values: dict[str, Any] = {"o": access.context.org_id, "c": conversation}
        await c.execute(insert, values | {"r": "user", "t": body.question, "s": "complete", "m": None})
        message = (
            await c.execute(insert, values | {"r": "assistant", "t": "", "s": "streaming", "m": model})
        ).scalar_one()
    return conversation, message, history


def _line(name: str, data: Any) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post(
    "/orgs/{org_id}/ask", response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {}}}}
)
async def ask(body: Question, access: Member, db: Db, limiter: Limiter, request: Request) -> StreamingResponse:
    """Answers from the documents this person can read. Sends the events `start`, `stage`, `text` and `done`.

    Closing the connection stops the answer; what is written so far is kept.
    """
    await limiter.check(ASK, str(access.user_id))
    state = request.app.state
    if not await state.model.ready():
        raise AppError(503, "model_unavailable", "The language model is not ready yet.", {"Retry-After": "10"})
    conversation, message, history = await _begin(db, access, body, state.model.name)
    assistant, answer, started = Assistant(db, state.embedder, state.model), Answer(), time.perf_counter()

    async def events() -> AsyncIterator[str]:
        answer.status = "stopped"  # until the end is reached: an interrupted request leaves this behind
        try:
            yield _line("start", {"conversation_id": str(conversation), "message_id": str(message)})
            running = assistant.answer(access.context, body.question, history, body.language, body.kb_id, answer)
            async for event in running:
                yield _line(event.name, event.data)
            if answer.status == "stopped":
                answer.status = "complete"
        except (asyncio.CancelledError, GeneratorExit):
            raise
        except Exception:
            answer.status, answer.error = "failed", "internal"
            state.log.exception("answer failed")
        finally:
            # Runs on its own, because this request may already be cancelled
            saving = asyncio.create_task(store_answer(db, access.context, message, answer, state.model, started))
            state.saving.add(saving)
            saving.add_done_callback(state.saving.discard)
            await asyncio.shield(saving)
        async with db.tenant(access.context) as c:
            messages = await _messages(c, conversation)
        yield _line("done", next(m for m in messages if m.id == message).model_dump(mode="json"))

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"cache-control": "no-store", "x-accel-buffering": "no"}
    )
