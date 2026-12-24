#!/usr/bin/env bash
# Starts the real API on a fresh database for the browser tests. Needs PostgreSQL (superuser) and Redis.
set -euo pipefail; cd "$(dirname "$0")/../../backend"
ADMIN="${COLOPHON_TEST_ADMIN_URL:-postgresql://postgres@/postgres?host=/tmp&port=5499}"; NAME=colophon_e2e; REDIS="${COLOPHON_TEST_REDIS_URL:-redis://localhost:6399/1}"
psql -X -q "$ADMIN" -c "DROP DATABASE IF EXISTS $NAME WITH (FORCE)" -c "CREATE DATABASE $NAME"
DB="${ADMIN/\/postgres\?//$NAME?}"; [ "$DB" = "$ADMIN" ] && DB="${ADMIN%/postgres}/$NAME"
psql -X -q "$DB" -v owner_password=e2e -v api_password=e2e -v worker_password=e2e -f migrations/sql/bootstrap.sql
url() { python3 - "$DB" "$1" <<'P'
import sys, urllib.parse as u
p = u.urlsplit(sys.argv[1]); host = p.netloc.rpartition("@")[2]
print(u.urlunsplit(("postgresql+psycopg", f"{sys.argv[2]}:e2e@{host}", p.path, p.query, "")))
P
}
COLOPHON_MIGRATION_URL="$(url app_owner)" uv run -q --frozen alembic upgrade head
uv run -q --frozen python -c "import redis,sys; redis.Redis.from_url(sys.argv[1]).flushdb()" "$REDIS"
export COLOPHON_DATABASE_URL="$(url app_api)" COLOPHON_REDIS_URL="$REDIS" COLOPHON_PUBLIC_ORIGINS='["http://localhost:3102"]' COLOPHON_LOG_LEVEL=WARNING
python3 ../frontend/e2e/model.py & MODEL=$!  # stands in for the language model
python3 tests/fake_google.py 8130 & GOOGLE=$!  # stands in for Google
G=http://127.0.0.1:8130; export COLOPHON_GOOGLE_CONSENT_URL=$G/consent COLOPHON_GOOGLE_TOKEN_URL=$G/token COLOPHON_GOOGLE_REVOKE_URL=$G/revoke COLOPHON_GOOGLE_API_URL=$G/drive/v3
COLOPHON_SECRETS_KEY="$(printf 'ab%.0s' $(seq 32))"; export COLOPHON_SECRETS_KEY
export COLOPHON_EMBEDDING_URL=http://127.0.0.1:8110 COLOPHON_LLM_URL=http://127.0.0.1:8120 COLOPHON_STORAGE_DIR; COLOPHON_STORAGE_DIR="$(mktemp -d)"
COLOPHON_DATABASE_URL="$(url app_worker)" uv run -q --frozen python -m app.worker & WORKER=$!
trap 'kill $MODEL $GOOGLE $WORKER $API 2>/dev/null; rm -rf "$COLOPHON_STORAGE_DIR"' EXIT; trap 'exit 0' TERM INT
uv run -q --frozen uvicorn --factory app.main:create_app --port 8100 --no-access-log --no-server-header & API=$!
wait $API
