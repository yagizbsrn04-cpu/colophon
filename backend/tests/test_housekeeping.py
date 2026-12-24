import os
import time
from pathlib import Path
from uuid import uuid4

import psycopg
from test_documents import Place, drain, place, worker  # noqa: F401
from test_identity import app  # noqa: F401

from app.housekeeping import clean_files, clean_rows
from app.knowledge.storage import LocalStorage
from app.worker import Worker


async def test_only_what_is_useless_goes(place: Place, worker: Worker, admin: psycopg.Connection) -> None:
    await place.upload(place.owner)
    await drain(worker)
    org = (place.org,)
    admin.execute("UPDATE jobs SET created_at = now() - interval '15 days' WHERE org_id = %s", org)
    user = admin.execute("SELECT user_id FROM memberships WHERE org_id = %s", org).fetchone()[0]
    old = "INSERT INTO sessions (user_id, token_hash, expires_at) VALUES (%s, %s, now() - CAST(%s AS interval)) RETURNING id"
    gone, kept = (admin.execute(old, (user, uuid4().bytes, age)).fetchone()[0] for age in ("31 days", "1 day"))
    entries = admin.execute("SELECT count(*) FROM audit_log WHERE org_id = %s", org).fetchone()
    await clean_rows(worker.db)
    left = {r[0] for r in admin.execute("SELECT id FROM sessions WHERE user_id = %s", (user,)).fetchall()}
    assert gone not in left and kept in left and len(left) == 2, "the session in use stays"
    assert admin.execute("SELECT count(*) FROM jobs WHERE org_id = %s AND status = 'succeeded'", org).fetchone() == (0,)
    assert admin.execute("SELECT count(*) FROM audit_log WHERE org_id = %s", org).fetchone() == entries
    assert (await place.owner.get("/me")).status_code == 200


def _file(root: Path, org: str, age: float) -> Path:
    path = root / org / str(uuid4()) / str(uuid4()) / str(uuid4())
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x")
    os.utime(path, (time.time() - age, time.time() - age))
    return path


async def test_files_without_a_document(
    place: Place, worker: Worker, admin: psycopg.Connection, tmp_path: Path
) -> None:
    storage = LocalStorage(tmp_path)
    old, new = _file(tmp_path, place.org, 90_000), _file(tmp_path, place.org, 10)
    document = (await place.upload(place.owner)).json()["id"]
    known = _file(tmp_path, place.org, 90_000)
    key = "/".join(known.relative_to(tmp_path).parts)
    admin.execute("UPDATE document_versions SET storage_key = %s WHERE document_id = %s", (key, document))
    forgotten = storage.incoming / "upload"
    forgotten.write_bytes(b"x")
    os.utime(forgotten, (0, 0))
    assert await clean_files(worker.db, storage) == 1
    assert (old.exists(), new.exists(), known.exists(), forgotten.exists()) == (False, True, True, False)


async def test_a_wrong_database_does_not_delete_everything(place: Place, worker: Worker, tmp_path: Path) -> None:
    files = [_file(tmp_path, place.org, 90_000) for _ in range(12)]
    assert await clean_files(worker.db, LocalStorage(tmp_path)) == 0
    assert all(f.exists() for f in files)


def test_the_api_cannot_clean_up(admin: psycopg.Connection) -> None:
    assert admin.execute("SELECT has_function_privilege('app_api', 'app.housekeeping()', 'EXECUTE')").fetchone() == (
        False,
    )
