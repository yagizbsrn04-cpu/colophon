"""Removes what nobody can use any more: rows the database can judge itself, and files no document points to."""

import asyncio
import logging
import time
from uuid import UUID

from sqlalchemy import text

from app.core.database import Database, TenantContext
from app.knowledge.storage import LocalStorage

log = logging.getLogger("app.housekeeping")
YOUNG = 24 * 3600  # seconds; a file may be stored a moment before its row
FEW = 10


async def clean_rows(db: Database) -> None:
    async with db.without_tenant() as c:
        done = (await c.execute(text("SELECT * FROM app.housekeeping()"))).all()
    if found := {r.what: r.removed for r in done if r.removed}:
        log.info("cleaned up", extra={"removed": found})


async def clean_files(db: Database, storage: LocalStorage, young: float = YOUNG) -> int:
    """A crash between storing a file and storing its row leaves a file behind."""
    before = time.time() - young
    files = await asyncio.to_thread(storage.stored)
    await asyncio.to_thread(storage.clear_incoming, before)
    lost: list[str] = []
    for org in {key.split("/")[0] for key in files}:
        async with db.tenant(TenantContext(UUID(org))) as c:
            known = set((await c.execute(text("SELECT storage_key FROM document_versions"))).scalars())
        lost += [k for k, changed in files.items() if k.startswith(f"{org}/") and k not in known and changed < before]
    # If most files look lost, the database is the more likely suspect, for example after an old backup was restored
    if len(lost) > FEW and len(lost) * 2 > len(files):
        log.error("too many files without a document, nothing deleted", extra={"lost": len(lost), "all": len(files)})
        return 0
    for key in lost:
        await storage.delete_prefix(key)
    if lost:
        log.info("files without a document deleted", extra={"count": len(lost)})
    return len(lost)
