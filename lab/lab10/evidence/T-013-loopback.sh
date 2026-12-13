set -eu
tps_root=$(mktemp -d)
tps_pid=
trap 'if [ -n "$tps_pid" ]; then kill "$tps_pid" 2>/dev/null || true; fi; rm -rf "$tps_root"' EXIT
tps_rev=$(git rev-parse "${1:-1b1eb44}")
printf 'Revision: %s\n' "$tps_rev"
git archive "$tps_rev" | tar -xf - -C "$tps_root"
tps_python="$(pwd)/.venv/bin/python"
cd "$tps_root"
mkdir .tps-test
if "$tps_python" -m django check --deploy --fail-level WARNING --settings=backend.web.settings; then
  printf 'Deploy check exit code: 0\n'
else
  printf 'Deploy check exit code: %s\n' "$?"
fi
"$tps_python" -m django migrate --settings=backend.web.settings --noinput
"$tps_python" -m django load_idea_demo --settings=backend.web.settings
"$tps_python" -m django runserver 127.0.0.1:8891 --settings=backend.web.settings --noreload > .tps-test/tps.log 2>&1 &
tps_pid=$!
for i in {1..30}; do
  kill -0 "$tps_pid"
  if curl -fsS http://127.0.0.1:8891/ -o /dev/null 2>/dev/null; then break; fi
  sleep .2
done
"$tps_python" - <<'PY'
from math import ceil
from time import perf_counter
from urllib.request import urlopen

host = "http://127.0.0.1:8891"
paths = ("/", "/avia/", "/hotels/", "/ground/", "/tours/", "/ideas/")
durations = []
window = perf_counter()
for _ in range(10):
    for path in paths:
        t = perf_counter()
        with urlopen(host + path, timeout=3) as response:
            assert response.status == 200
            assert b"<main" in response.read()
        durations.append((perf_counter() - t) * 1000)
print(f"count={len(durations)} http_200={len(durations)} concurrency=1 "
      f"window_s={perf_counter()-window:.3f} "
      f"p95_ms={sorted(durations)[ceil(.95 * len(durations))-1]:.3f} max_ms={max(durations):.3f}")
print("routes=" + ",".join(paths))
PY
