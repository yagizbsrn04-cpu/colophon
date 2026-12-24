"""Keeps a knowledge base equal to a Google Drive folder. Runs in the worker.

- The first run reads the whole folder. Later runs ask Google only for what changed. A changed folder, a lost place in the list of changes,
  or a day since the last complete reading lead to a complete reading again.
- A document is open to the members Google would let find it, plus the person who connected the account. Whatever is unclear stays closed.
- Files that were deleted, moved out or put into the bin disappear here too. Nothing is deleted after an incomplete reading.
"""

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.database import Database
from app.core.errors import AppError
from app.core.secrets import SecretBox, SecretsUnavailable
from app.core.settings import Settings
from app.ingestion.process import KIND
from app.jobs.queue import Job, JobQueue, enqueue
from app.knowledge.filetypes import MIME, detect
from app.knowledge.storage import LocalStorage, document_prefix

from .google import FOLDER, AppRejected, CursorExpired, Gone, GoogleDrive, NeedsReconnect, TooLarge

log = logging.getLogger("app.connectors")
CONNECT, SYNC, REMOVE = "connector.connect", "connector.sync", "connector.remove"
MOST_FILES, MOST_FOLDERS, DEPTH = 5_000, 1_000, 20
_GOOGLE = "application/vnd.google-apps."
EXPORT = {_GOOGLE + "document": "docx", _GOOGLE + "spreadsheet": "xlsx", _GOOGLE + "presentation": "pptx"}
DIRECT = {mime: extension for extension, mime in MIME.items()}


def redirect_uri(settings: Settings) -> str:
    return f"{settings.public_origins[0]}/api/v1/connectors/google/callback"


class _Vanished(Exception):
    pass


@dataclass(slots=True)
class Work:
    job: Job
    row: Row[Any]
    drive: GoogleDrive


class Connectors:
    def __init__(self, settings: Settings, db: Database, queue: JobQueue, storage: LocalStorage) -> None:
        self.settings, self.db, self.queue, self.storage = settings, db, queue, storage
        self.box = SecretBox(settings)
        self.pause = 1.0

    def handlers(self) -> dict[str, Callable[[Job], Awaitable[None]]]:
        return {CONNECT: self.connect, SYNC: self.sync, REMOVE: self.remove}

    async def schedule(self) -> None:
        async with self.db.without_tenant() as c:
            await c.execute(text("SELECT app.enqueue_syncs()"))

    # ----- One piece of work -----

    async def _open(self, job: Job) -> Work | None:
        async with self.db.tenant(job.context) as c:
            row = (
                await c.execute(
                    text(
                        "SELECT k.*, a.client_id, a.secret_ciphertext FROM connectors k JOIN connector_apps a ON a.org_id = k.org_id AND a.provider = k.provider WHERE k.id = :i"
                    ),
                    {"i": UUID(job.payload["connector_id"])},
                )
            ).first()
        if row is None:
            return None
        secret = self.box.open(row.secret_ciphertext, job.org_id, "client")
        token = self.box.open(row.token_ciphertext, job.org_id, "token") if row.token_ciphertext else ""
        drive = GoogleDrive(self.settings, row.client_id, secret, token)
        drive.pause = self.pause
        return Work(job, row, drive)

    async def _done(self, job: Job, change: str = "", **values: Any) -> None:
        async with self.db.tenant(job.context) as c:
            if change:
                await c.execute(
                    text(f"UPDATE connectors SET {change}, job_id = NULL WHERE id = :i"),  # noqa: S608 - constants of this module
                    {"i": UUID(job.payload["connector_id"]), **values},
                )
            await self.queue.complete(c, job)

    async def _guarded(self, job: Job, work: Callable[[Work], Awaitable[None]]) -> None:
        """Errors that no repetition can heal become a state a person can act on. All others go back to the queue."""
        opened = None
        try:
            opened = await self._open(job)
            if opened is None:
                await self._done(job)
                return
            await work(opened)
        except NeedsReconnect as exc:
            await self._done(
                job, "status = 'reconnect', error = :e", e="scope" if str(exc) == "scope_missing" else "consent"
            )
        except AppRejected as exc:
            code = {
                "accessNotConfigured": "api_disabled",
                "SERVICE_DISABLED": "api_disabled",
                "too_many": "too_many",
            }.get(str(exc), "app")
            await self._done(job, "status = 'failed', error = :e", e=code)
        except SecretsUnavailable:
            await self._done(job, "status = 'reconnect', error = 'key'")
        except Gone:
            await self._done(job, "status = 'failed', error = 'folder'")
        finally:
            if opened:
                await opened.drive.close()

    # ----- Connecting -----

    async def connect(self, job: Job) -> None:
        await self._guarded(job, self._connect)

    async def _connect(self, w: Work) -> None:
        org = w.job.org_id
        if w.row.code_ciphertext:
            code = self.box.open(w.row.code_ciphertext, org, "code")
            verifier = self.box.open(w.row.verifier_ciphertext, org, "verifier")
            grant = await w.drive.exchange(code, verifier, redirect_uri(self.settings))
            async with self.db.tenant(w.job.context) as c:  # stored at once: a code works only one time
                await c.execute(
                    text(
                        "UPDATE connectors SET token_ciphertext = :t, code_ciphertext = NULL, verifier_ciphertext = NULL WHERE id = :i"
                    ),
                    {"t": self.box.seal(grant.refresh_token, org, "token"), "i": w.row.id},
                )
        account, folder = await w.drive.account(), await w.drive.file(w.row.folder_id)
        if folder["mimeType"] != FOLDER or folder.get("trashed"):
            raise Gone
        async with self.db.tenant(w.job.context) as c:
            kb = w.row.kb_id
            if kb is None:
                kb = (
                    await c.execute(
                        text(
                            "INSERT INTO knowledge_bases (org_id, workspace_id, name, description) SELECT :o, id, :n, 'Google Drive' FROM workspaces ORDER BY id LIMIT 1 RETURNING id"
                        ),
                        {"o": org, "n": folder["name"][:120]},
                    )
                ).scalar_one()
                # Everybody may open the base; each document decides for itself who can see it. Nobody changes it here.
                await c.execute(text("INSERT INTO kb_grants VALUES (:o, :k, :o, 'read')"), {"o": org, "k": kb})
            await c.execute(
                text(
                    "UPDATE connectors SET status = 'active', error = NULL, account = :a, folder_name = :n, kb_id = :k, cursor = NULL, next_sync_at = now() + interval '15 minutes' WHERE id = :i"
                ),
                {"a": account, "n": folder["name"], "k": kb, "i": w.row.id},
            )
            await c.execute(
                text(
                    "INSERT INTO audit_log (org_id, actor_id, action, target_type, target_id, detail) VALUES (:o, :u, 'connector.connected', 'connector', :i, CAST(:d AS jsonb))"
                ),
                {"o": org, "u": w.row.user_id, "i": w.row.id, "d": json.dumps({"name": folder["name"]})},
            )
            await enqueue(c, org, SYNC, f"{w.row.id}:{uuid4()}", {"connector_id": str(w.row.id)})
            await self.queue.complete(c, w.job)

    # ----- Removing -----

    async def remove(self, job: Job) -> None:
        """Withdraws the permission at Google and deletes everything that came from there."""
        opened = None
        try:
            opened = await self._open(job)
            if opened and opened.row.token_ciphertext:
                await opened.drive.revoke()
        except SecretsUnavailable:
            log.warning("a token could not be read, so it was not withdrawn", extra={"job_id": job.id})
        finally:
            if opened:
                await opened.drive.close()
        connector = UUID(job.payload["connector_id"])
        async with self.db.tenant(job.context) as c:
            kb = (await c.execute(text("SELECT kb_id FROM connectors WHERE id = :i"), {"i": connector})).scalar()
            await c.execute(text("DELETE FROM connectors WHERE id = :i"), {"i": connector})
            if kb:
                await c.execute(text("DELETE FROM knowledge_bases WHERE id = :k"), {"k": kb})
                await enqueue(c, job.org_id, "storage.delete", str(kb), {"prefix": f"{job.org_id}/{kb}"})
            await self.queue.complete(c, job)

    # ----- Synchronizing -----

    async def sync(self, job: Job) -> None:
        async with self.db.tenant(
            job.context
        ) as c:  # one at a time: a second job for the same folder has nothing to do
            mine = await c.execute(
                text(
                    "UPDATE connectors SET job_id = :j WHERE id = :i AND status = 'active' AND (job_id IS NULL OR job_id = :j"
                    " OR NOT EXISTS (SELECT 1 FROM jobs WHERE id = connectors.job_id AND status IN ('pending', 'running')))"
                ),
                {"j": job.id, "i": UUID(job.payload["connector_id"])},
            )
            if not mine.rowcount:
                await self.queue.complete(c, job)
                return
        await self._guarded(job, self._sync)

    async def _sync(self, w: Work) -> None:
        cursor, complete = w.row.cursor, True
        if cursor and w.row.kb_id and w.row.listed_at:
            async with self.db.tenant(w.job.context) as c:
                fresh = (await c.execute(text("SELECT :t > now() - interval '1 day'"), {"t": w.row.listed_at})).scalar()
                known = {
                    r.external_id: r
                    for r in await c.execute(
                        text("SELECT * FROM connector_items WHERE connector_id = :i"), {"i": w.row.id}
                    )
                }
            if fresh:
                try:
                    changes, cursor = await w.drive.changes(cursor)
                    complete = await self._changed(w, changes, known)
                except CursorExpired:
                    complete = True
        if w.row.kb_id is None:  # the knowledge base was deleted by hand
            raise Gone
        if complete:
            cursor = await w.drive.now()  # taken before reading, so that nothing in between is missed
            await self._everything(w)
        async with self.db.tenant(w.job.context) as c:
            await c.execute(
                text(
                    "UPDATE connectors SET cursor = :c, listed_at = CASE WHEN :all THEN now() ELSE listed_at END, last_synced_at = now(), error = NULL, job_id = NULL,"
                    " files = (SELECT count(*) FROM connector_items WHERE connector_id = :i AND status = 'synced'),"
                    " problems = (SELECT count(*) FROM connector_items WHERE connector_id = :i AND status IN ('skipped', 'failed')) WHERE id = :i"
                ),
                {"c": cursor, "all": complete, "i": w.row.id},
            )
            await self.queue.complete(c, w.job)

    async def _changed(self, w: Work, changes: list[dict[str, Any]], known: dict[str, Row[Any]]) -> bool:
        """Applies single files. Returns True if the whole folder has to be read."""
        folders = {w.row.folder_id} | {i for i, r in known.items() if r.folder}
        latest = {c["fileId"]: c for c in changes}
        if any(i in folders for i in latest):
            return True
        relevant = []
        for i, change in latest.items():
            file = change.get("file") or {}
            inside = not change.get("removed") and not file.get("trashed") and set(file.get("parents", [])) & folders
            if inside and file["mimeType"] == FOLDER:
                return True
            if inside or i in known:
                relevant.append((i, file if inside else None))
        for i, wanted in relevant:
            if wanted is None:
                await self._drop(w, [i])
            else:
                await self._file(w, wanted, known.get(i))
        return False

    async def _everything(self, w: Work) -> None:
        root = await w.drive.file(w.row.folder_id)
        if root.get("trashed"):
            raise Gone
        async with self.db.tenant(w.job.context) as c:
            known = {
                r.external_id: r
                for r in await c.execute(text("SELECT * FROM connector_items WHERE connector_id = :i"), {"i": w.row.id})
            }
        seen: set[str] = set()
        level, folders, files = [w.row.folder_id], {w.row.folder_id}, []
        for _ in range(DEPTH):
            below = []
            for folder in level:
                try:
                    listed = [f async for f in w.drive.children(folder)]
                except Gone:
                    if folder == w.row.folder_id:
                        raise
                    continue  # this one was deleted a moment ago
                for file in listed:
                    if file["id"] in seen or file["id"] in folders:
                        continue
                    if file["mimeType"] == FOLDER:
                        folders.add(file["id"])
                        below.append(file["id"])
                        await self._note(w, file, "folder", None)
                    else:
                        seen.add(file["id"])
                        files.append(file)
                    if len(files) > MOST_FILES or len(folders) > MOST_FOLDERS:
                        raise AppRejected("too_many")
            level = below
            if not level:
                break
        await self._drop(
            w, [i for i in known if i not in seen and i not in folders]
        )  # first what must not be found any more
        for file in files:
            await self._file(w, file, known.get(file["id"]))

    async def _note(self, w: Work, file: dict[str, Any], status: str, reason: str | None, **more: Any) -> None:
        async with self.db.tenant(w.job.context) as c:
            await self._remember(c, w, file, status, reason, **more)

    async def _remember(
        self, c: AsyncConnection, w: Work, file: dict[str, Any], status: str, reason: str | None,
        document: UUID | None = None, content: str | None = None, access: str | None = None,
    ) -> None:  # fmt: skip
        await c.execute(
            text(
                "INSERT INTO connector_items (org_id, connector_id, external_id, folder, name, document_id, content, access, status, reason)"
                " VALUES (:o, :i, :x, :f, :n, :d, :c, :a, :s, :r) ON CONFLICT (connector_id, external_id) DO UPDATE SET name = excluded.name, document_id = excluded.document_id,"
                " content = excluded.content, access = excluded.access, status = excluded.status, reason = excluded.reason"
            ),
            {
                "o": w.job.org_id, "i": w.row.id, "x": file["id"], "f": status == "folder", "n": file["name"][:500],
                "d": document, "c": content, "a": access, "s": status, "r": reason,
            },
        )  # fmt: skip

    async def _drop(self, w: Work, gone: list[str]) -> None:
        for external in gone:
            async with self.db.tenant(w.job.context) as c:
                row = (
                    await c.execute(
                        text(
                            "DELETE FROM connector_items WHERE connector_id = :i AND external_id = :x RETURNING document_id"
                        ),
                        {"i": w.row.id, "x": external},
                    )
                ).first()
                if row and row.document_id:
                    await self._delete_document(c, w, row.document_id)

    async def _delete_document(self, c: AsyncConnection, w: Work, document: UUID) -> None:
        kb = (
            await c.execute(text("DELETE FROM documents WHERE id = :d RETURNING kb_id"), {"d": document})
        ).scalar_one_or_none()
        if kb:
            prefix = document_prefix(w.job.org_id, kb, document)
            await enqueue(c, w.job.org_id, "storage.delete", str(document), {"prefix": prefix})

    async def _readers(self, c: AsyncConnection, w: Work, file: dict[str, Any]) -> tuple[bool, list[UUID]]:
        """(open to everybody in the knowledge base, members who may read it).

        "Anyone with the link" is not "anyone": Google does not let others find such a file, so neither does the search here.
        Groups cannot be looked up with read-only rights and count for nobody.
        """
        addresses, domains = [], []
        for p in file.get("permissions", []):
            if p.get("deleted"):
                continue
            if p["type"] == "anyone" and p.get("allowFileDiscovery"):
                return True, []
            if p["type"] == "user" and p.get("emailAddress"):
                addresses.append(p["emailAddress"].lower())
            if p["type"] == "domain" and p.get("allowFileDiscovery") and p.get("domain"):
                domains.append(p["domain"].lower())
        found = await c.execute(
            text("SELECT app.members_by_address(CAST(:a AS text[]), CAST(:d AS text[]))"),
            {"a": addresses, "d": domains},
        )
        return False, sorted({w.row.user_id, *found.scalars()})

    async def _file(self, w: Work, file: dict[str, Any], before: Row[Any] | None) -> None:
        mime = file["mimeType"]
        extension = EXPORT.get(mime) or DIRECT.get(mime)
        problem = (
            "type" if extension is None
            else "download" if not file.get("capabilities", {}).get("canDownload", True)
            else "too_large" if int(file.get("size", 0)) > self.settings.max_upload_bytes
            else None
        )  # fmt: skip
        document = before.document_id if before else None
        if problem or extension is None:
            async with self.db.tenant(w.job.context) as c:
                if document:
                    await self._delete_document(c, w, document)
                await self._remember(c, w, file, "skipped", problem)
            return
        content = file.get("md5Checksum") or file["modifiedTime"]
        async with self.db.tenant(w.job.context) as c:
            public, readers = await self._readers(c, w, file)
        access = hashlib.sha256(f"{public}{readers}".encode()).hexdigest()
        if before and document and before.status == "synced" and before.content == content:
            if before.access != access or before.name != file["name"][:500]:
                async with self.db.tenant(w.job.context) as c:
                    await self._set_access(c, w, document, public, readers)
                    await c.execute(
                        text("UPDATE documents SET title = :t WHERE id = :d"), {"t": file["name"][:300], "d": document}
                    )
                    await self._remember(c, w, file, "synced", None, document, content, access)
            return
        if before and before.status == "failed" and before.content == content:
            return  # the same bytes would fail again
        if (
            before and document and before.access != access
        ):  # a right that was taken away must not wait for the download
            async with self.db.tenant(w.job.context) as c:
                await self._set_access(c, w, document, public, readers)
        await self._fetch(w, file, extension, document, content, access, public, readers)

    async def _fetch(
        self, w: Work, file: dict[str, Any], extension: str, document: UUID | None, content: str, access: str,
        public: bool, readers: list[UUID],
    ) -> None:  # fmt: skip
        name = file["name"][:290]
        if not name.lower().endswith(f".{extension}"):
            name = f"{name}.{extension}"
        temporary, version, new = self.storage.temporary(), uuid4(), document is None
        document = document or uuid4()
        key = f"{document_prefix(w.job.org_id, w.row.kb_id, document)}/{version}"
        try:
            try:
                await w.drive.download(
                    file["id"],
                    MIME[extension] if file["mimeType"] in EXPORT else None,
                    temporary,
                    self.settings.max_upload_bytes,
                )
                await asyncio.to_thread(detect, temporary, name)
            except TooLarge:
                await self._note(
                    w, file, "failed", "too_large", document=None if new else document, content=content, access=access
                )
                return
            except Gone:  # deleted between the list and the download; the next run sees it
                return
            except AppError as exc:
                await self._note(
                    w, file, "failed", exc.code, document=None if new else document, content=content, access=access
                )
                return
            size = (await asyncio.to_thread(temporary.stat)).st_size
            with await asyncio.to_thread(temporary.open, "rb") as data:
                digest = (await asyncio.to_thread(hashlib.file_digest, data, "sha256")).digest()
            await self.storage.adopt(temporary, key)
            try:
                async with self.db.tenant(w.job.context) as c:
                    if new:
                        await c.execute(
                            text(
                                "INSERT INTO documents (id, org_id, kb_id, title, source, external_id, restricted) VALUES (:d, :o, :k, :t, 'google_drive', :x, true)"
                            ),
                            {
                                "d": document,
                                "o": w.job.org_id,
                                "k": w.row.kb_id,
                                "t": file["name"][:300],
                                "x": file["id"],
                            },
                        )
                    else:
                        found = await c.execute(
                            text("UPDATE documents SET title = :t WHERE id = :d"),
                            {"t": file["name"][:300], "d": document},
                        )
                        if not found.rowcount:
                            raise _Vanished
                    await self._set_access(c, w, document, public, readers)
                    await c.execute(
                        text(
                            "INSERT INTO document_versions (id, org_id, document_id, version, storage_key, sha256, mime_type, byte_size, file_name)"
                            " SELECT :v, :o, :d, coalesce(max(version), 0) + 1, :key, :sha, :mime, :size, :name FROM document_versions WHERE document_id = :d"
                        ),
                        {
                            "v": version, "o": w.job.org_id, "d": document, "key": key, "sha": digest,
                            "mime": MIME[extension], "size": size, "name": name,
                        },
                    )  # fmt: skip
                    await enqueue(c, w.job.org_id, KIND, str(version), {"version_id": str(version)})
                    await self._remember(c, w, file, "synced", None, document, content, access)
            except _Vanished:  # deleted here by hand while it was fetched; the next complete reading brings it back
                await self.storage.delete_prefix(key)
            except BaseException:
                await self.storage.delete_prefix(key)
                raise
        finally:
            await asyncio.to_thread(temporary.unlink, missing_ok=True)

    async def _set_access(self, c: AsyncConnection, w: Work, document: UUID, public: bool, readers: list[UUID]) -> None:
        await c.execute(text("DELETE FROM document_grants WHERE document_id = :d"), {"d": document})
        if readers:
            await c.execute(
                text("INSERT INTO document_grants VALUES (:o, :d, :p, 'read')"),
                [{"o": w.job.org_id, "d": document, "p": p} for p in readers],
            )
        await c.execute(text("UPDATE documents SET restricted = :r WHERE id = :d"), {"r": not public, "d": document})
