"""The background worker: takes jobs from the database, one tenant at a time."""

import asyncio
import contextlib
import logging
import signal
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

from app.connectors.sync import Connectors
from app.core.database import Database
from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.embedding.client import Embedder, RemoteEmbedder
from app.housekeeping import clean_files, clean_rows
from app.ingestion.process import KIND, process_document
from app.jobs.queue import Job, JobQueue, LeaseLost
from app.knowledge.storage import LocalStorage
from app.retrieval.index import EMBED, TERMS, embed_document, index_document_terms

log = logging.getLogger("app.worker")
LEASE = 60


class Worker:
    def __init__(self, settings: Settings, embedder: Embedder | None = None) -> None:
        self.db = Database(settings)
        self.embedder = embedder or RemoteEmbedder(settings.embedding_url, settings.embedding_model)
        self.queue = JobQueue(self.db, LEASE)
        self.storage = LocalStorage(settings.storage_dir)
        self.connectors = Connectors(settings, self.db, self.queue, self.storage)
        self.stopping = asyncio.Event()
        self._next_check = self._next_cleaning = 0.0
        self.handlers: dict[str, Callable[[Job], Awaitable[None]]] = {
            KIND: self._process,
            "storage.delete": self._delete_files,
            TERMS: self._terms,
            EMBED: self._embed,
            **self.connectors.handlers(),
        }

    async def _process(self, job: Job) -> None:
        await process_document(self.db, self.queue, self.storage, self.embedder.model.id, job)

    async def _terms(self, job: Job) -> None:
        await index_document_terms(self.db, self.queue, job)

    async def _embed(self, job: Job) -> None:
        if job.payload["model_id"] != self.embedder.model.id:  # the model was changed while the job waited
            async with self.db.tenant(job.context) as c:
                await self.queue.complete(c, job)
            return
        await embed_document(self.db, self.queue, self.embedder, job)

    async def _delete_files(self, job: Job) -> None:
        prefix = str(job.payload["prefix"])
        if not prefix.startswith(f"{job.org_id}/"):
            raise ValueError("a job may delete files of its own organization only")
        await self.storage.delete_prefix(prefix)
        async with self.db.tenant(job.context) as c:
            await self.queue.complete(c, job)

    async def run_one(self) -> bool:
        kinds = [k for k in self.handlers if k != EMBED]
        if (job := await self.queue.claim(kinds)) is None and await self.embedder.ready():
            job = await self.queue.claim([EMBED])  # last, so that new uploads never wait for it
        if job is None:
            return False
        beat = asyncio.create_task(self._keep_lease(job))
        try:
            await self.handlers[job.kind](job)
        except LeaseLost:
            log.warning("lease lost", extra={"job_id": job.id})
        except Exception as exc:
            log.error("job failed", exc_info=exc, extra={"job_id": job.id, "attempt": job.attempt})
            with contextlib.suppress(LeaseLost):
                await self._failed(job, type(exc).__name__)
        finally:
            beat.cancel()
        return True

    async def _failed(self, job: Job, error: str) -> None:
        if job.kind == KIND:
            status = "failed" if job.attempt >= 5 else "queued"
            async with self.db.tenant(job.context) as c:
                await c.execute(
                    text("UPDATE document_versions SET status = :s, error = :e WHERE id = :v"),
                    {
                        "s": status,
                        "e": "internal" if status == "failed" else None,
                        "v": UUID(job.payload["version_id"]),
                    },
                )
        await self.queue.fail(job, error)

    async def _keep_lease(self, job: Job) -> None:
        while True:
            await asyncio.sleep(LEASE / 3)
            try:
                await self.queue.renew(job)
            except LeaseLost:
                return
            except Exception as exc:
                log.warning("could not renew a lease", extra={"error": type(exc).__name__})

    async def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                busy = await self.run_one()
            except Exception as exc:  # the database is away; keep trying
                log.error("worker cannot reach the queue", extra={"error": type(exc).__name__})
                busy = False
            if not busy:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.stopping.wait(), 1)

    async def _recover(self, heartbeat: Path) -> None:
        while not self.stopping.is_set():
            try:
                if moved := await self.queue.recover():
                    log.warning("recovered jobs of a stopped worker", extra={"count": moved})
                await self.connectors.schedule()
                if time.monotonic() >= self._next_check:
                    self._next_check = time.monotonic() + 600
                    async with self.db.without_tenant() as c:
                        await c.execute(
                            text("SELECT app.enqueue_embeddings(CAST(:m AS smallint))"), {"m": self.embedder.model.id}
                        )
                if time.monotonic() >= self._next_cleaning:
                    self._next_cleaning = time.monotonic() + 6 * 3600
                    await clean_rows(self.db)
                    await clean_files(self.db, self.storage)
                await asyncio.to_thread(heartbeat.touch)  # read by the container's health check
            except Exception as exc:
                log.error("recovery failed", extra={"error": type(exc).__name__})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stopping.wait(), 15)

    async def run(self, parallel: int) -> None:
        await self.db.verify_role()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.stopping.set)  # finishes the current jobs first
        log.info("worker started", extra={"parallel": parallel})
        await asyncio.gather(self._recover(Path("/tmp/worker-alive")), *(self._loop() for _ in range(parallel)))  # noqa: S108
        await self.embedder.close()
        await self.db.close()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    asyncio.run(Worker(settings).run(settings.worker_parallel))


if __name__ == "__main__":
    main()
