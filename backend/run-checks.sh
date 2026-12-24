#!/usr/bin/env bash
# Runs every backend check. COLOPHON_TEST_ADMIN_URL must point to a PostgreSQL superuser with pgvector available.
set -uo pipefail; fail=0
step() { echo "== $1"; shift; "$@" || { echo "FAILED: $*"; fail=1; }; }
step format uv run --frozen ruff format --check .
step lint uv run --frozen ruff check .
step types uv run --frozen mypy
step tests uv run --frozen pytest -q
step contract bash -c "uv run --frozen python export_openapi.py | diff -q - ../frontend/lib/openapi.json"
exit $fail
