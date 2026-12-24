"""Rules every future table has to follow. A migration that forgets one fails here."""

import psycopg

# Tables where any member may write rows of the own tenant, with the reason. Everything else needs a stricter rule.
OPEN_WRITES = {
    "query_events": "insert only",
    "llm_calls": "insert only",
    "audit_log": "insert only",
    "jobs": "insert only",
}
WITH_ORG = """SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'org_id'
              WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'"""


def names(admin: psycopg.Connection, sql: str) -> set[str]:
    return {r[0] for r in admin.execute(sql).fetchall()}


def test_every_tenant_table_is_isolated(admin: psycopg.Connection) -> None:
    tables = names(admin, WITH_ORG)
    assert len(tables) > 30
    assert tables <= names(admin, "SELECT relname FROM pg_class WHERE relrowsecurity")
    assert tables <= names(admin, "SELECT tablename FROM pg_policies WHERE policyname = 'tenant'")


def test_only_reference_tables_lack_row_security(admin: psycopg.Connection) -> None:
    found = names(admin, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND NOT rowsecurity")
    assert found == {"plans", "embedding_models"}


def test_every_write_has_a_rule(admin: psycopg.Connection) -> None:
    writable = names(
        admin,
        f"""SELECT DISTINCT t.relname FROM ({WITH_ORG}) t(relname), unnest(ARRAY['INSERT','UPDATE','DELETE']) w
            WHERE has_table_privilege('app_api', 'public.' || t.relname, w)""",
    )
    restricted = names(admin, "SELECT tablename FROM pg_policies WHERE permissive = 'RESTRICTIVE' AND cmd <> 'SELECT'")
    assert writable - restricted == set(OPEN_WRITES)


def test_foreign_keys_between_tenant_tables_include_the_tenant(admin: psycopg.Connection) -> None:
    loose = names(
        admin,
        """SELECT con.conrelid::regclass || '.' || con.conname FROM pg_constraint con
           JOIN pg_attribute f ON f.attrelid = con.confrelid AND f.attname = 'org_id'
           JOIN pg_attribute h ON h.attrelid = con.conrelid AND h.attname = 'org_id'
           WHERE con.contype = 'f' AND NOT h.attnum = ANY (con.conkey)""",
    )
    assert loose == set()


def test_hashes_and_secrets_are_unreadable(admin: psycopg.Connection) -> None:
    readable = names(
        admin,
        """SELECT table_name || '.' || column_name FROM information_schema.columns
           WHERE table_schema = 'public' AND column_name ~ '(_hash|_ciphertext)$'
             AND has_column_privilege('app_api', 'public.' || table_name, column_name, 'SELECT')""",
    )
    assert readable == set()


def test_privileged_functions_are_safe(admin: psycopg.Connection) -> None:
    definer = "SELECT proname FROM pg_proc WHERE pronamespace = 'app'::regnamespace AND prosecdef"
    unsafe = f"{definer} AND NOT 'search_path=pg_catalog, public, pg_temp' = ANY (coalesce(proconfig, '{{}}'))"
    assert names(admin, unsafe) == set()
    assert names(admin, f"{definer} AND has_function_privilege('app_api', oid, 'EXECUTE')") == {
        "member_role",
        "manages_kb",
        "credentials",
        "my_password_hash",
        "open_session",
        "resolve_session",
        "resolve_key",
        "membership",
        "create_organization",
        "sign_up",
        "invitation",
        "accept_invitation",
        "sign_up_invited",
        "kb_level",
        "may_write_document",
        "finish_connection",
        "usage",
        "retry_jobs",
        "claim_evaluation",
        "claim_research",  # returns ids only: whose run is next
    }
    assert not admin.execute("SELECT has_database_privilege('app_api', current_database(), 'TEMP')").fetchone()[0]


def test_tenant_rules_are_all_the_same(admin: psycopg.Connection) -> None:
    rules = names(
        admin,
        "SELECT DISTINCT qual || ' / ' || with_check FROM pg_policies WHERE policyname = 'tenant' AND tablename <> 'organizations'",
    )
    assert len(rules) == 1 and "app.org_id()" in next(iter(rules))
