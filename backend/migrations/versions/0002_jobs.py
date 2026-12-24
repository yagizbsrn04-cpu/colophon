"""Job functions for the worker: claim across tenants, recover jobs of dead workers."""

from alembic import op

revision, down_revision = "0002", "0001"


def upgrade() -> None:
    op.execute("ALTER TABLE jobs ADD COLUMN max_attempts int NOT NULL DEFAULT 5 CHECK (max_attempts > 0)")
    op.execute("""
        CREATE FUNCTION app.claim_job(kinds text[], lease_seconds int)
        RETURNS TABLE (id uuid, org_id uuid, kind text, payload jsonb, attempts int)
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          UPDATE jobs j SET status = 'running', attempts = j.attempts + 1,
                 lease_until = now() + make_interval(secs => lease_seconds)
          WHERE j.id = (SELECT p.id FROM jobs p
                        WHERE p.status = 'pending' AND p.run_after <= now() AND p.kind = ANY (kinds)
                        ORDER BY p.run_after, p.id LIMIT 1 FOR UPDATE SKIP LOCKED)
          RETURNING j.id, j.org_id, j.kind, j.payload, j.attempts $$""")
    op.execute("""
        CREATE FUNCTION app.recover_jobs() RETURNS int
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
          WITH late AS (SELECT id FROM jobs WHERE status = 'running' AND lease_until < now() FOR UPDATE SKIP LOCKED),
          moved AS (UPDATE jobs j SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'pending' END,
                           lease_until = NULL, last_error = 'The worker stopped before finishing'
                    FROM late WHERE j.id = late.id RETURNING 1)
          SELECT count(*)::int FROM moved $$""")
    op.execute("REVOKE ALL ON FUNCTION app.claim_job(text[], int), app.recover_jobs() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app.claim_job(text[], int), app.recover_jobs() TO app_worker")


def downgrade() -> None:
    op.execute("DROP FUNCTION app.claim_job(text[], int), app.recover_jobs()")
    op.execute("ALTER TABLE jobs DROP COLUMN max_attempts")
