#!/usr/bin/env bash
# The fresh-install test's package cache on Simone, started by fresh.py before a run (never a system service):
#   - PyPI through proxpi (port 3141, as pypi_cache.py runs it): every package, kept in ~/hiro-fresh/cache/pypi
#   - uv's Pythons through python_mirror.py (port 3142): kept in ~/hiro-fresh/cache/python
# A file is downloaded from the internet the first time a machine asks for it, then served from Simone's disk. A new
# package reaches every machine that asks while it downloads, from Simone, as it arrives.
# proxpi lives in its own tool folder (~/hiro-fresh/tools), never among the account's uv tools (the live WhatsApp
# channel's). Nothing needs sudo. Already running and answering: nothing is done. One that listens but doesn't answer
# (proxpi wedged after 9 days up, and every lab run failed) is ended and started again; so is a package cache started
# from other files than these, once no run uses it.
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
end_holders() {  # port
  local pids; pids=$(holders "$1")
  [ -n "$pids" ] && kill $pids 2>/dev/null || true
  for _ in $(seq 1 10); do listening "$1" || return 0; sleep 1; done
  pids=$(holders "$1")
  [ -n "$pids" ] && kill -9 $pids 2>/dev/null || true
  sleep 1
}
end_wedged() {  # port, page, name
  if listening "$1" && ! answers "$1" "$2"; then
    echo "cache: $3 on :$1 listens but doesn't answer: started again" >&2
    end_holders "$1"
  fi
}
# A package cache that runs from other files (an older lab's) is ended, unless a machine is taken: its run may be
# downloading through it
end_outdated() {  # port, what it should be made of, the leases' folder
  listening "$1" || return 0
  [ "$(curl -s -f -m 10 "http://127.0.0.1:$1/made-of" || true)" != "$2" ] || return 0
  if compgen -G "$3/*.json" >/dev/null; then
    echo "cache: proxpi on :$1 runs from other files, and a run may use it: left as it is" >&2
  else
    echo "cache: proxpi on :$1 runs from other files: started again" >&2
    end_holders "$1"
  fi
}

main() {
mkdir -p "$CACHE/pypi" "$CACHE/python"
end_wedged "$PYPI_PORT" /health proxpi
end_wedged "$PYTHON_PORT" / "the Python mirror"
# Without \r: a Windows checkout may hold the same file with either line ending
made_of=$(cat "$ROOT/cache-start.sh" "$ROOT/pypi_cache.py" | tr -d '\r' | sha256sum | cut -d' ' -f1)
end_outdated "$PYPI_PORT" "$made_of" "$ROOT/leases"

if ! listening "$PYPI_PORT"; then
  if [ ! -x "$ROOT/bin/gunicorn" ]; then
    UV_TOOL_DIR="$ROOT/tools" UV_TOOL_BIN_DIR="$ROOT/bin" \
      uv tool install --quiet "gunicorn==27.0.1" --with "proxpi==1.3.1" --python 3.12
  fi
  # proxpi's defaults lose the files at a restart (a temporary folder), keep 5 GB and wait on a silent PyPI for ever.
  # A file on its way to a machine holds one thread until it is all there, and a machine's uv asks for up to 50 at once:
  # enough threads for every machine of the lab and the index beside them (with 8, uv gave up on the index at 30 s)
  ulimit -n 8192  # each thread's connection, each download's connection and file
  CACHE_MADE_OF="$made_of" PROXPI_CACHE_DIR="$CACHE/pypi" PROXPI_CACHE_SIZE=$((30 * 1024 * 1024 * 1024)) \
    PROXPI_CONNECT_TIMEOUT=10 PROXPI_READ_TIMEOUT=60 \
    nohup "$ROOT/bin/gunicorn" --bind "0.0.0.0:$PYPI_PORT" --threads 400 --pythonpath "$ROOT" "pypi_cache:app()" \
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
