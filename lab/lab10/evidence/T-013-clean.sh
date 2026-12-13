#!/bin/bash
set -euo pipefail

tps_revision=$(git rev-parse "${1:-HEAD}")
tps_clean_dir=$(mktemp -d)
tps_partner_pid=
tps_web_pid=
cleanup() {
  if [ -n "$tps_web_pid" ]; then kill "$tps_web_pid" 2>/dev/null || true; fi
  if [ -n "$tps_partner_pid" ]; then kill "$tps_partner_pid" 2>/dev/null || true; fi
  rm -rf "$tps_clean_dir"
}
trap cleanup EXIT
git archive "$tps_revision" | tar -xf - -C "$tps_clean_dir"
tps_source_modules="$(pwd)/node_modules"
export NODE_PATH="${NODE_PATH:-$tps_source_modules}"
cd "$tps_clean_dir"
printf 'Revision: %s\n' "$tps_revision"
python3.12 --version
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-web.txt
.venv/bin/python -m pip check
mkdir -p .tps-test
.venv/bin/python -m django migrate --settings=backend.web.settings --noinput
.venv/bin/python -m django migrate --settings=backend.web.settings --noinput
.venv/bin/python -m django load_idea_demo --settings=backend.web.settings
.venv/bin/python -m django reconcile_orders --once --settings=backend.web.settings
.venv/bin/python -m django check --settings=backend.web.settings
.venv/bin/python -m django makemigrations --check --dry-run --settings=backend.web.settings
.venv/bin/python -m compileall -q backend
.venv/bin/python -m unittest discover -s backend/tests -v
export PYTHONPATH=.:backend/tests
for check in T-006-rating T-007-stops T-008-display T-009-review; do
  .venv/bin/python "lab/lab10/evidence/$check.py"
done
.venv/bin/python lab/lab10/evidence/T-010-review.py
.venv/bin/python lab/lab10/evidence/T-011-review.py
.venv/bin/python lab/lab10/evidence/T-012-review.py
.venv/bin/python lab/lab10/evidence/T-012-migration.py
.venv/bin/python lab/lab10/evidence/T-013-review.py
.venv/bin/python lab/lab10/evidence/T-013-sort.py
.venv/bin/python lab/lab10/evidence/T-013-media-audit.py
.venv/bin/python lab/lab10/evidence/T-013-editorial-media.py
.venv/bin/python lab/lab10/evidence/T-013-recovery.py
# Playwright can come from the repository's Node environment or NODE_PATH.
node -e 'require.resolve("playwright")'
for number in 005 006 007 008 009 010 011 012; do
  node "lab/lab10/evidence/T-${number}-browser-flow.cjs"
done
.venv/bin/python -m backend.web.test_partners --port 8765 > .tps-test/partners.log 2>&1 &
tps_partner_pid=$!
.venv/bin/python -m django runserver 127.0.0.1:8000 --settings=backend.web.settings --noreload > .tps-test/web.log 2>&1 &
tps_web_pid=$!
for attempt in {1..30}; do
  kill -0 "$tps_web_pid" "$tps_partner_pid"
  if curl -fsS http://127.0.0.1:8000/ideas/ -o /dev/null 2>/dev/null && curl -fsS http://127.0.0.1:8765/catalog -o /dev/null 2>/dev/null; then break; fi
  sleep .2
done
node lab/lab10/evidence/T-005-review-browser.cjs
node lab/lab10/evidence/T-013-home.cjs
curl -fsS http://127.0.0.1:8000/ideas/ -o /dev/null -w 'README catalogue HTTP %{http_code} in %{time_total} s\n'
