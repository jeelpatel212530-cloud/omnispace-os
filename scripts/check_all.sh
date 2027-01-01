#!/bin/bash
# Everything that must pass before a commit. Stops at the first failure.
#   scripts/check_all.sh          style, types, security patterns, version stamps, scripts (seconds)
#   scripts/check_all.sh full     and all tests, also in a real browser (about ten minutes)
#
# PYTHON is the Python with requirements.txt and requirements-dev.txt (default: ./.venv/bin/python).
# With TEST_DATABASE_URL the tests run a second time on PostgreSQL; TEST_MYSQL and TEST_MYSQL_WITHOUT_TLS: see tests/test_source_databases.py
set -e; cd "$(dirname "$0")/.."; export PYTHONPATH=$PWD
PYTHON=${PYTHON:-$PWD/.venv/bin/python}; LOGS=${LOGS:-$(mktemp -d)}; bin=$(dirname "$PYTHON")
eval "$(sed -n 's/^ *run: \(ruff check.*\)/\1/p' .github/workflows/ci.yml | sed "s#^ruff#$bin/ruff#")"
"$bin/mypy" backend/config.py backend/logging_utils.py backend/licensing.py backend/svg_sanitizer.py backend/scheduler.py backend/gpu_adapter.py | tail -1
! "$bin/bandit" -q -c pyproject.toml -r backend/ -ll 2>&1 | grep -A4 Issue
"$PYTHON" scripts/sync_asset_version.py --check | grep -q '"in_sync": true' || { echo "Run scripts/sync_asset_version.py: a file in frontend/ has changed."; exit 1; }
for f in frontend/*.js; do node --check "$f"; done
if [ "$1" = full ]; then
  database=$TEST_DATABASE_URL; unset TEST_DATABASE_URL
  "$PYTHON" -m pytest -p no:cacheprovider -q --ignore=tests/e2e > "$LOGS/sqlite.txt" 2>&1 || { grep -E "^(FAILED|ERROR)" "$LOGS/sqlite.txt"; exit 1; }
  echo "tests on SQLite: passed"
  if [ -n "$database" ]; then
    TEST_DATABASE_URL=$database "$PYTHON" -m pytest -p no:cacheprovider -q --ignore=tests/e2e > "$LOGS/postgres.txt" 2>&1 || { grep -E "^(FAILED|ERROR)" "$LOGS/postgres.txt"; exit 1; }
    echo "tests on PostgreSQL: passed"
  fi
  for t in test_playwright_e2e test_daily_jobs test_every_button test_detailed_3d test_festive test_architect; do
    "$PYTHON" "tests/e2e/$t.py" > "$LOGS/$t.txt" 2>&1 || { echo "$t: FAILED"; grep -A3 "\[FAIL\]" "$LOGS/$t.txt" || tail -5 "$LOGS/$t.txt"; exit 1; }
    echo "$t: $(grep -c "\[PASS\]" "$LOGS/$t.txt") passed"
  done
fi
echo "ALL GOOD"
