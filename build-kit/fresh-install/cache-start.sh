#!/usr/bin/env bash
# The fresh-install test's package cache on Simone, started by fresh.py before a run (never a system service):
#   - PyPI through proxpi (port 3141): every package, kept in ~/hiro-fresh/cache/pypi
#   - uv's Pythons through python_mirror.py (port 3142): kept in ~/hiro-fresh/cache/python
# A file is downloaded from the internet the first time a machine asks for it, then served from Simone's disk.
# proxpi lives in its own tool folder (~/hiro-fresh/tools), never among the account's uv tools (the live WhatsApp
# channel's). Nothing needs sudo. Already running and answering: nothing is done. One that listens but doesn't answer
# (proxpi wedged after 9 days up, and every lab run failed) is ended and started again.
#
#     cache-start.sh
# Sourced, it only defines its functions (test_fresh.py).
set -euo pipefail
ROOT="$HOME/hiro-fresh"
CACHE="$ROOT/cache"
PYPI_PORT=3141
PYTHON_PORT=3142

listening() { ss -ltn "( sport = :$1 )" | grep -q LISTEN; }
# Any HTTP answer within 10 s (the mirror answers its root with 404); 000 is no answer
answers() { [ "$(curl -s -m 10 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1$2")" != "000" ]; }
# The processes holding a port, by the port alone (never another process's command line)
holders() { ss -ltnpH "( sport = :$1 )" | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u; }
end_wedged() {  # port, page, name
  if listening "$1" && ! answers "$1" "$2"; then
    echo "cache: $3 on :$1 listens but doesn't answer: started again" >&2
    local pids; pids=$(holders "$1")
    [ -n "$pids" ] && kill $pids 2>/dev/null || true
    for _ in $(seq 1 10); do listening "$1" || return 0; sleep 1; done
    pids=$(holders "$1")
    [ -n "$pids" ] && kill -9 $pids 2>/dev/null || true
    sleep 1
  fi
}

main() {
mkdir -p "$CACHE/pypi" "$CACHE/python"
end_wedged "$PYPI_PORT" /health proxpi
end_wedged "$PYTHON_PORT" / "the Python mirror"

if ! listening "$PYPI_PORT"; then
  if [ ! -x "$ROOT/bin/gunicorn" ]; then
    UV_TOOL_DIR="$ROOT/tools" UV_TOOL_BIN_DIR="$ROOT/bin" \
      uv tool install --quiet "gunicorn==27.0.1" --with "proxpi==1.3.1" --python 3.12
  fi
  # proxpi's defaults lose the files at a restart (a temporary folder) and keep 5 GB. Its download wait stays the
  # default (0.9 s, then the machine is sent to PyPI, so a new file comes twice the first time): a long wait holds one
  # of its 8 workers per new file, and a run's many new files then leave none for the index (uv gives up at 30 s)
  PROXPI_CACHE_DIR="$CACHE/pypi" PROXPI_CACHE_SIZE=$((30 * 1024 * 1024 * 1024)) \
    nohup "$ROOT/bin/gunicorn" --bind "0.0.0.0:$PYPI_PORT" --threads 8 proxpi.server:app \
    >>"$CACHE/pypi.log" 2>&1 &
fi
if ! listening "$PYTHON_PORT"; then
  nohup python3 "$ROOT/python_mirror.py" "$CACHE/python" "$PYTHON_PORT" >>"$CACHE/python.log" 2>&1 &
fi
for _ in $(seq 1 30); do answers "$PYPI_PORT" /health && answers "$PYTHON_PORT" / && break; sleep 1; done
answers "$PYPI_PORT" /health && answers "$PYTHON_PORT" / || { echo "the cache doesn't answer: see $CACHE/*.log" >&2; exit 1; }
echo "cache: PyPI on :$PYPI_PORT, Pythons on :$PYTHON_PORT ($(du -sh "$CACHE" | cut -f1) kept)"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
