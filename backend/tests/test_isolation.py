"""Attacks on the real database layer with the real application roles."""

import asyncio
import random
from typing import Any

import psycopg
import pytest
from conftest import Server, Tenant, settings_for
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.database import Database, TenantContext, UnsafeDatabaseRole

Pair = tuple[Tenant, Tenant]


async def run(db: Database, context: TenantContext, sql: str, **values: Any) -> Any:
    """Rows of a query, the count of a write, or the class of the database's refusal. Always rolled back."""
    try:
        async with db.tenant(context) as c:
            result = await c.execute(text(sql), values)
            out = result.fetchall() if result.returns_rows else result.rowcount
            await c.rollback()
            return out
    except DBAPIError as exc:
        return type(exc.orig)


@pytest.mark.parametrize(
    "table", ["documents", "chunks", "chunk_terms", "document_versions", "knowledge_bases", "users"]
)
async def test_no_row_of_another_tenant(api_db: Database, tenants: Pair, table: str) -> None:
    a, b = tenants
    rows = await run(
        api_db, a.context("owner"), f"SELECT * FROM {table}" if table != "users" else "SELECT id FROM users"
    )
    assert rows and rows is not InsufficientPrivilege
    text_of = str(rows)
    assert all(str(x) not in text_of for x in (b.org, b.kb, b.open_doc, b.secret_doc, *b.people.values()))


async def test_no_context_reads_nothing(api_db: Database, tenants: Pair) -> None:
    async with api_db.without_tenant() as c:
        for table in ("organizations", "memberships", "documents", "chunks"):
            assert (await c.execute(text(f"SELECT count(*) FROM {table}"))).scalar() == 0


async def test_restricted_document_is_invisible_everywhere(api_db: Database, tenants: Pair) -> None:
    a, _ = tenants
    for table, column in (("documents", "id"), ("chunks", "document_id"), ("chunk_terms", "document_id")):
        sql = f"SELECT {column} FROM {table}"
        assert {r[0] for r in await run(api_db, a.context("viewer"), sql)} == {a.open_doc}
        assert {r[0] for r in await run(api_db, a.context("owner"), sql)} == {a.open_doc, a.secret_doc}


ATTACKS: list[tuple[str, str, str, Any]] = [
    ("viewer", "edits all documents", "UPDATE documents SET title = 'x'", 0),
    ("editor", "edits all documents, reaches one", "UPDATE documents SET title = 'x'", 1),
    ("editor", "deletes all documents, reaches one", "DELETE FROM documents", 1),
    (
        "editor",
        "opens a restricted document",
        "INSERT INTO document_grants VALUES (:org, :secret, :me, 'read')",
        InsufficientPrivilege,
    ),
    (
        "editor",
        "takes over a knowledge base",
        "INSERT INTO kb_grants VALUES (:org, :kb, :me, 'manage')",
        InsufficientPrivilege,
    ),
    ("viewer", "makes herself owner", "UPDATE memberships SET role = 'owner'", 0),
    (
        "admin",
        "makes himself owner",
        "UPDATE memberships SET role = 'owner' WHERE user_id = :me",
        InsufficientPrivilege,
    ),
    ("admin", "removes the owner", "DELETE FROM memberships WHERE role = 'owner'", 0),
    (
        "owner",
        "writes into another tenant",
        "INSERT INTO tags (org_id, name) VALUES (:other, 'x')",
        InsufficientPrivilege,
    ),
    (
        "owner",
        "refers to another tenant",
        "INSERT INTO folders (org_id, kb_id, name) VALUES (:org, :other_kb, 'x')",
        InsufficientPrivilege,
    ),
    ("owner", "rewrites the audit log", "UPDATE audit_log SET action = 'x'", InsufficientPrivilege),
    ("owner", "lowers recorded usage", "DELETE FROM llm_calls", InsufficientPrivilege),
    ("owner", "changes the plan", "UPDATE subscriptions SET plan_id = 'x'", InsufficientPrivilege),
    ("owner", "reads password hashes", "SELECT password_hash FROM users", InsufficientPrivilege),
    ("owner", "reads all columns of users", "SELECT * FROM users", InsufficientPrivilege),
    ("viewer", "marks her email verified", "UPDATE users SET email_verified_at = now()", InsufficientPrivilege),
    (
        "viewer",
        "reads another tenant's readers",
        "SELECT app.readers(:other, :other_kb, :kb, false)",
        InsufficientPrivilege,
    ),
    ("viewer", "claims a job", "SELECT * FROM app.claim_job(ARRAY['x'], 60)", InsufficientPrivilege),
    ("viewer", "shadows a table", "CREATE TEMP TABLE memberships (role text)", InsufficientPrivilege),
    (
        "viewer",
        "edits the migration record",
        "UPDATE migrations.alembic_version SET version_num = 'x'",
        InsufficientPrivilege,
    ),
    ("viewer", "turns row security off", "ALTER TABLE documents DISABLE ROW LEVEL SECURITY", InsufficientPrivilege),
]


@pytest.mark.parametrize(("role", "name", "sql", "expected"), ATTACKS, ids=[f"{a[0]} {a[1]}" for a in ATTACKS])
async def test_attack(api_db: Database, tenants: Pair, role: str, name: str, sql: str, expected: Any) -> None:
    a, b = tenants
    known = {"org": a.org, "kb": a.kb, "secret": a.secret_doc, "me": a.people[role], "other": b.org, "other_kb": b.kb}
    assert await run(api_db, a.context(role), sql, **{k: v for k, v in known.items() if f":{k}" in sql}) == expected


async def test_personal_rows_are_private(api_db: Database, tenants: Pair) -> None:
    a, _ = tenants
    assert {r[0] for r in await run(api_db, a.context("owner"), "SELECT user_id FROM notifications")} == {
        a.people["owner"]
    }


async def test_grant_and_revocation_apply_at_once(api_db: Database, admin: psycopg.Connection, tenants: Pair) -> None:
    a, _ = tenants
    count = "SELECT count(*) FROM chunks"
    admin.execute("INSERT INTO document_grants VALUES (%s, %s, %s, 'read')", (a.org, a.secret_doc, a.people["viewer"]))
    assert (await run(api_db, a.context("viewer"), count))[0][0] == 2
    admin.execute("DELETE FROM document_grants WHERE document_id = %s", (a.secret_doc,))
    assert (await run(api_db, a.context("viewer"), count))[0][0] == 1


async def test_pooled_connections_never_carry_context_over(api_db: Database, tenants: Pair) -> None:
    async def visit(i: int) -> None:
        tenant = tenants[i % 2]
        if i % 7 == 0:
            async with api_db.without_tenant() as c:
                assert (await c.execute(text("SELECT count(*) FROM documents"))).scalar() == 0
            return
        try:
            async with api_db.tenant(tenant.context("owner")) as c:
                rows = (await c.execute(text("SELECT org_id FROM documents"))).scalars().all()
                assert set(rows) == {tenant.org}
                await asyncio.sleep(random.random() / 100)
                if i % 5 == 0:
                    raise KeyError  # a request that fails half-way must not leak either
        except KeyError:
            pass

    await asyncio.gather(*(visit(i) for i in range(400)))


async def test_worker_sees_one_tenant_and_no_accounts(worker_db: Database, tenants: Pair) -> None:
    a, _ = tenants
    context = TenantContext(a.org)
    assert {r[0] for r in await run(worker_db, context, "SELECT id FROM documents")} == {a.open_doc, a.secret_doc}
    assert await run(worker_db, context, "SELECT id FROM users") is InsufficientPrivilege


@pytest.mark.parametrize("role", ["app_owner", "superuser"])
async def test_service_refuses_a_role_that_bypasses_isolation(server: Server, role: str) -> None:
    settings = settings_for(server, role)
    if role == "superuser":
        settings = settings.model_copy(update={"database_url": type(settings.database_url)(_admin_url(server))})
    db = Database(settings)
    with pytest.raises(UnsafeDatabaseRole):
        await db.verify_role()
    await db.close()


def _admin_url(server: Server) -> str:
    user = server.parts.get("user", "postgres")
    url = server.url(user)
    return url.replace(f"{user}-test-password", server.parts.get("password", "x"))
