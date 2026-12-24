import psycopg
import pytest
from alembic import command
from conftest import Server, settings_for

from app.main import newest_revision


def objects(server: Server) -> tuple[int, int]:
    with psycopg.connect(server.admin) as c:
        tables = c.execute("SELECT count(*) FROM pg_tables WHERE schemaname IN ('public', 'app')").fetchone()[0]
        return tables, c.execute("SELECT count(*) FROM pg_namespace WHERE nspname = 'app'").fetchone()[0]


def test_up_down_up_gives_the_same_schema(empty_server: Server) -> None:
    config = empty_server.alembic()
    command.upgrade(config, "head")
    first = empty_server.dump()
    assert "CREATE TABLE public.documents" in first  # two empty dumps must not pass
    command.downgrade(config, "-1")
    command.upgrade(config, "head")
    assert empty_server.dump() == first
    command.downgrade(config, "base")
    assert objects(empty_server) == (0, 0)
    command.upgrade(config, "head")
    assert empty_server.dump() == first


def test_owner_is_not_a_superuser(server: Server, admin: psycopg.Connection) -> None:
    flags = "SELECT rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = %s"
    for role in ("app_owner", "app_api", "app_worker"):
        assert admin.execute(flags, (role,)).fetchone() == (False, False, False), role


def test_failed_migration_leaves_nothing(empty_server: Server) -> None:
    with psycopg.connect(empty_server.admin, autocommit=True) as c:
        c.execute("CREATE TABLE public.subscriptions (id int)")  # collides late in the baseline
        c.execute("ALTER TABLE public.subscriptions OWNER TO app_owner")
    with pytest.raises(psycopg.errors.DuplicateTable):
        command.upgrade(empty_server.alembic(), "head")
    assert objects(empty_server) == (1, 0)


def test_expected_revision_matches(server: Server, admin: psycopg.Connection) -> None:
    assert admin.execute("SELECT version_num FROM migrations.alembic_version").fetchone()[0] == newest_revision()
    assert settings_for(server).environment == "test"
