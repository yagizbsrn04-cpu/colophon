"""Fills the search index. Only the worker runs this."""

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.database import Database
from app.embedding.client import Embedder
from app.jobs.queue import Job, JobQueue

from .terms import index_terms

TERMS, EMBED = "search.terms", "search.embed"
_BATCH = 16


def passage_text(headings: Iterable[str], content: str) -> str:
    """The headings above a passage are part of what it says."""
    return "\n".join([*headings, content])


async def store_terms(c: AsyncConnection, document_id: UUID, language: str | None) -> None:
    """Replaces the terms of all passages of a document, in the caller's transaction."""
    await c.execute(text("DELETE FROM chunk_terms WHERE document_id = :d"), {"d": document_id})
    rows = (
        await c.execute(
            text("SELECT id, org_id, kb_id, heading_path, content FROM chunks WHERE document_id = :d"),
            {"d": document_id},
        )
    ).all()
    total = 0
    for row in rows:
        counts, length = index_terms(passage_text(row.heading_path, row.content), language)
        total += length
        await c.execute(text("UPDATE chunks SET term_count = :n WHERE id = :c"), {"n": length, "c": row.id})
        if counts:
            await c.execute(
                text(
                    "INSERT INTO chunk_terms (org_id, kb_id, document_id, chunk_id, length, term, tf)"
                    " SELECT :o, :k, :d, :c, :n, * FROM unnest(CAST(:terms AS text[]), CAST(:tf AS int[]))"
                ),
                {
                    "o": row.org_id,
                    "k": row.kb_id,
                    "d": document_id,
                    "c": row.id,
                    "n": length,
                    "terms": list(counts),
                    "tf": list(counts.values()),
                },
            )
    await c.execute(
        text(
            "UPDATE document_versions SET words = :w, passages = :n, embedded_by = NULL WHERE id = (SELECT version_id FROM chunks WHERE document_id = :d LIMIT 1)"
        ),
        {"w": total, "n": len(rows), "d": document_id},
    )


async def index_document_terms(db: Database, queue: JobQueue, job: Job) -> None:
    document_id = UUID(job.payload["document_id"])
    async with db.tenant(job.context) as c:
        row = (
            await c.execute(
                text(
                    "SELECT v.language FROM documents d JOIN document_versions v ON v.id = d.current_version_id WHERE d.id = :d FOR UPDATE OF d"
                ),
                {"d": document_id},
            )
        ).first()
        if row is not None:
            await store_terms(c, document_id, row.language)
        await queue.complete(c, job)


async def embed_document(db: Database, queue: JobQueue, embedder: Embedder, job: Job) -> None:
    """In small steps, so that a stopped worker loses little and a long document does not hold a transaction open."""
    model, key = embedder.model, {"d": UUID(job.payload["document_id"]), "m": embedder.model.id}
    while True:
        async with db.tenant(job.context) as c:
            rows = (
                await c.execute(
                    text(
                        "SELECT id, heading_path, content FROM chunks c WHERE document_id = :d"
                        " AND NOT EXISTS (SELECT 1 FROM chunk_embeddings e WHERE e.chunk_id = c.id AND e.model_id = :m) ORDER BY ordinal LIMIT :n"
                    ),
                    key | {"n": _BATCH},
                )
            ).all()
            if not rows:
                await c.execute(
                    text(
                        "UPDATE document_versions SET embedded_by = :m WHERE id = (SELECT version_id FROM chunks WHERE document_id = :d LIMIT 1)"
                    ),
                    key,
                )
                await c.execute(
                    text("DELETE FROM chunk_embeddings WHERE document_id = :d AND model_id <> :m"), key
                )  # vectors of an earlier model
                await queue.complete(c, job)
                return
        vectors = await embedder.embed([passage_text(r.heading_path, r.content) for r in rows], "passage", 180)
        async with db.tenant(job.context) as c:
            # Joined to the passages: a document processed again in the meantime has new ones, and these are dropped
            await c.execute(
                text(
                    "INSERT INTO chunk_embeddings (org_id, kb_id, document_id, chunk_id, model_id, embedding)"
                    f" SELECT c.org_id, c.kb_id, c.document_id, c.id, :m, CAST(v AS vector({model.dimensions}))"
                    " FROM unnest(CAST(:ids AS uuid[]), CAST(:vectors AS text[])) x (id, v) JOIN chunks c ON c.id = x.id"
                    " ON CONFLICT DO NOTHING"
                ),
                {"m": model.id, "ids": [r.id for r in rows], "vectors": vectors},
            )
