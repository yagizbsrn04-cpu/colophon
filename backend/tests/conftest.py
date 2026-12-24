"""Tests run against a real PostgreSQL with pgvector. COLOPHON_TEST_ADMIN_URL must be a superuser connection."""

import os
import subprocess
import tempfile
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import URL

from app.core.database import Database, TenantContext
from app.core.settings import Settings

ROOT = Path(__file__).parents[1]
# In the environment, because pytest and the test files load this module separately
STORAGE = Path(os.environ.setdefault("COLOPHON_TEST_STORAGE", tempfile.mkdtemp(prefix="colophon-test-")))
REDIS = os.environ.get("COLOPHON_TEST_REDIS_URL", "redis://localhost:6399/0")
ADMIN = os.environ.get("COLOPHON_TEST_ADMIN_URL", "postgresql://postgres@/postgres?host=/tmp&port=5499")


@dataclass
class Server:
    name: str
    parts: dict[str, str] = field(default_factory=lambda: {k: str(v) for k, v in conninfo_to_dict(ADMIN).items()})

    def url(self, role: str) -> str:
        host = self.parts.get("host", "localhost")
        socket = host.startswith("/")
        return URL.create(
            "postgresql+psycopg",
            username=role,
            password=f"{role}-test-password",
            host=None if socket else host,
            port=None if socket else int(self.parts.get("port", 5432)),
            database=self.name,
            query={"host": host, "port": self.parts.get("port", "5432")} if socket else {},
        ).render_as_string(hide_password=False)

    @property
    def admin(self) -> str:
        return psycopg.conninfo.make_conninfo(ADMIN, dbname=self.name)

    def alembic(self) -> Config:
        config = Config()
        config.set_main_option("script_location", str(ROOT / "migrations"))
        config.attributes["url"] = self.url("app_owner")
        return config

    def psql(self, *args: str) -> None:
        subprocess.run(["psql", "-X", "-q", "-d", self.admin, *args], check=True, capture_output=True, text=True)

    def dump(self) -> str:
        out = subprocess.run(
            ["pg_dump", "--schema-only", "--restrict-key=test", "-d", self.admin], check=True, capture_output=True
        )
        return out.stdout.decode()


def _create() -> Server:
    server = Server(f"colophon_test_{uuid4().hex[:10]}")
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(server.name)))
    words = [f"{r}_password=app_{r}-test-password" for r in ("owner", "api", "worker")]
    server.psql(*[a for w in words for a in ("-v", w)], "-f", str(ROOT / "migrations/sql/bootstrap.sql"))
    return server


def _drop(server: Server) -> None:
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(psycopg.sql.SQL("DROP DATABASE {} WITH (FORCE)").format(psycopg.sql.Identifier(server.name)))


@pytest.fixture
def empty_server() -> Iterator[Server]:
    server = _create()
    yield server
    _drop(server)


@pytest.fixture(scope="session")
def server() -> Iterator[Server]:
    server = _create()
    command.upgrade(server.alembic(), "head")
    yield server
    _drop(server)


@pytest.fixture(scope="session")
def admin(server: Server) -> Iterator[psycopg.Connection]:
    with psycopg.connect(server.admin, autocommit=True) as c:
        yield c


def settings_for(server: Server, role: str = "app_api", **values: object) -> Settings:
    defaults = {"redis_url": REDIS, "storage_dir": STORAGE, "run_research": False, "secrets_key": "ab" * 32}
    return Settings(_env_file=None, environment="test", database_url=server.url(role), **(defaults | values))


@pytest.fixture(scope="session")
async def api_db(server: Server) -> AsyncIterator[Database]:
    db = Database(settings_for(server, database_pool_size=4, database_pool_wait_seconds=30))
    yield db
    await db.close()


@pytest.fixture(scope="session")
async def worker_db(server: Server) -> AsyncIterator[Database]:
    db = Database(settings_for(server, "app_worker", database_pool_size=8))
    yield db
    await db.close()


@dataclass
class Tenant:
    org: UUID
    kb: UUID
    open_doc: UUID
    secret_doc: UUID
    people: dict[str, UUID]

    def context(self, role: str) -> TenantContext:
        return TenantContext(self.org, self.people[role])


@pytest.fixture
def tenants(admin: psycopg.Connection) -> tuple[Tenant, Tenant]:
    """Two organizations. In each, everybody reads one document and only the owner reads the restricted one."""
    return _tenant(admin), _tenant(admin)


def _tenant(c: psycopg.Connection) -> Tenant:
    org, ws, kb = uuid4(), uuid4(), uuid4()
    t = Tenant(org, kb, uuid4(), uuid4(), {r: uuid4() for r in ("owner", "admin", "editor", "viewer")})
    c.execute("INSERT INTO organizations (id, name, slug) VALUES (%s, 'Org', %s)", (org, org.hex))
    for role, person in t.people.items():
        c.execute(
            "INSERT INTO users (id, email, name, password_hash) VALUES (%s, %s, %s, 'HASH')",
            (person, f"{person}@example.test", role),
        )
        c.execute("INSERT INTO memberships (org_id, user_id, role) VALUES (%s, %s, %s)", (org, person, role))
        c.execute("INSERT INTO notifications (org_id, user_id, kind, body) VALUES (%s, %s, 'x', '{}')", (org, person))
    c.execute("INSERT INTO workspaces (id, org_id, name) VALUES (%s, %s, 'W')", (ws, org))
    c.execute("INSERT INTO knowledge_bases (id, org_id, workspace_id, name) VALUES (%s, %s, %s, 'K')", (kb, org, ws))
    c.execute("INSERT INTO kb_grants VALUES (%s, %s, %s, 'write')", (org, kb, org))
    for doc, restricted in ((t.open_doc, False), (t.secret_doc, True)):
        c.execute(
            "INSERT INTO documents (id, org_id, kb_id, title, restricted, created_by) VALUES (%s, %s, %s, 'D', %s, %s)",
            (doc, org, kb, restricted, t.people["owner"]),
        )
        version, chunk = uuid4(), uuid4()
        c.execute(
            "INSERT INTO document_versions (id, org_id, document_id, version, storage_key, sha256, mime_type, byte_size)"
            " VALUES (%s, %s, %s, 1, 'k', '\\x00', 'text/plain', 1)",
            (version, org, doc),
        )
        c.execute(
            "INSERT INTO chunks (id, org_id, kb_id, document_id, version_id, ordinal, char_start, char_end, content,"
            " term_count) VALUES (%s, %s, %s, %s, %s, 0, 0, 1, 'secret', 1)",
            (chunk, org, kb, doc, version),
        )
        c.execute("INSERT INTO chunk_terms VALUES (%s, %s, %s, %s, 'secret', 1, 1)", (org, kb, doc, chunk))
    return t
