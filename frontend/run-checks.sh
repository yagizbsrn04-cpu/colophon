#!/usr/bin/env bash
# Runs every frontend check. Set CHROMIUM_PATH to use an installed browser.
set -uo pipefail; fail=0
step() { echo "== $1"; shift; "$@" || { echo "FAILED: $*"; fail=1; }; }
step types npx tsc --noEmit; step lint npx eslint .; step unit npx vitest run; step build npx next build; step browser npx playwright test
exit $fail
