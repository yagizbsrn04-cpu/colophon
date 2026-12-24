"""One document version from uploaded file to searchable passages."""

import asyncio
import json
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

from app.core.database import Database
from app.jobs.queue import Job, JobQueue, enqueue
from app.knowledge.filetypes import MIME
from app.knowledge.storage import Storage
from app.retrieval.index import EMBED, store_terms

from .chunk import Passage, split
from .language import detect_language
from .parse import Unreadable
from .sandbox import parse_safely

log = logging.getLogger("app.ingestion")
EXTENSION = {mime: extension for extension, mime in MIME.items()}
KIND = "document.process"


async def process_document(db: Database, queue: JobQueue, storage: Storage, model_id: int, job: Job) -> None:
    version_id = UUID(job.payload["version_id"])
    async with db.tenant(job.context) as c:
        row = (
            await c.execute(
                text(
                    "UPDATE document_versions SET status = 'parsing', error = NULL WHERE id = :v RETURNING document_id, version, storage_key, mime_type"
                ),
                {"v": version_id},
            )
        ).first()
        if row is None:  # deleted while it waited
            await queue.complete(c, job)
            return
    try:
        parsed = await parse_safely(EXTENSION[row.mime_type], Path(storage.local_copy(row.storage_key)))
    except Unreadable as exc:
        await _give_up(db, queue, job, version_id, exc.code)
        return
    passages = await asyncio.to_thread(split, parsed["blocks"])
    language = await asyncio.to_thread(detect_language, "\n".join(p.text for p in passages[:40]))
    warnings = (
        [{"code": "pages_without_text", "pages": parsed["empty_pages"][:50], "count": len(parsed["empty_pages"])}]
        if parsed["empty_pages"]
        else []
    )
    await _store(
        db,
        queue,
        job,
        model_id,
        version_id,
        row.document_id,
        row.version,
        passages,
        language,
        parsed["pages"],
        warnings,
    )
    log.info("document processed", extra={"version_id": version_id, "passages": len(passages), "language": language})


async def _store(
    db: Database,
    queue: JobQueue,
    job: Job,
    model_id: int,
    version_id: UUID,
    document_id: UUID,
    number: int,
    passages: list[Passage],
    language: str | None,
    pages: int | None,
    warnings: list[dict[str, object]],
) -> None:
    """Passages, status and job in one transaction: searches see the old version or the new one, never a mixture."""
    async with db.tenant(job.context) as c:
        document = (
            await c.execute(text("SELECT kb_id FROM documents WHERE id = :d FOR UPDATE"), {"d": document_id})
        ).first()
        if document is None:
            await queue.complete(c, job)
            return
        newer = await c.execute(
            text("SELECT 1 FROM document_versions WHERE document_id = :d AND version > :n AND status = 'ready'"),
            {"d": document_id, "n": number},
        )
        if newer.first() is None:
            await c.execute(text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id})
            await c.execute(
                text(
                    "INSERT INTO chunks (org_id, kb_id, document_id, version_id, ordinal, heading_path, page_from, page_to, char_start, char_end, content, term_count)"
                    " VALUES (:o, :k, :d, :v, :n, :h, :pf, :pt, :cs, :ce, :t, :w)"
                ),
                [
                    {"o": job.org_id, "k": document.kb_id, "d": document_id, "v": version_id, "n": i, "h": p.heading_path, "pf": p.page_from,
                     "pt": p.page_to, "cs": p.char_start, "ce": p.char_end, "t": p.text, "w": len(p.text.split())}
                    for i, p in enumerate(passages)
                ],
            )  # fmt: skip
            await store_terms(c, document_id, language)
            await c.execute(
                text("UPDATE documents SET current_version_id = :v WHERE id = :d"), {"v": version_id, "d": document_id}
            )
            # The meaning is indexed afterwards: until then the document is found by its words
            await enqueue(
                c, job.org_id, EMBED, f"{job.id}:{job.attempt}", {"document_id": str(document_id), "model_id": model_id}
            )
        await c.execute(
            text(
                "UPDATE document_versions SET status = 'ready', error = NULL, language = :l, page_count = :p, passages = :n, warnings = CAST(:w AS jsonb) WHERE id = :v"
            ),
            {"l": language, "p": pages, "n": len(passages), "w": json.dumps(warnings), "v": version_id},
        )
        await queue.complete(c, job)


async def _give_up(db: Database, queue: JobQueue, job: Job, version_id: UUID, code: str) -> None:
    """The file itself is the problem, so trying again would not help."""
    async with db.tenant(job.context) as c:
        await c.execute(
            text("UPDATE document_versions SET status = 'failed', error = :e WHERE id = :v"),
            {"e": code, "v": version_id},
        )
    await queue.fail(job, code, permanent=True)
