#!/usr/bin/env bash
# One run inside a fresh Linux machine (a throwaway VM on Simone, or a new WSL distro), started by fresh.py, never on a
# machine anyone uses: the probe (the machine itself: steps.sh), the machine set up for the run (the package cache,
# the pinned downloads), then each area picked, in order (areas/<area>/linux.sh).
#
#     run-linux.sh <bundle folder> <results folder> <areas, comma-separated>
#
# The bundle is fresh.py's (hiroleague/, hiroleague-code/, hello/, areas/). Each step's output goes to
# <results>/logs/NN-<step>.log and its line to <results>/steps.txt (steps.sh); fresh.py writes the result from them. <results>/finished says the run
# reached its end. The person has sudo without a password (the only shortcut).
set -u
BUNDLE="$1"
RESULTS="$2"
AREAS="$3"
export PATH="$HOME/.local/bin:$PATH"
export PYTHONIOENCODING=utf-8 COLUMNS=160 NO_COLOR=1
# A check runs its command in a bash of its own (steps.sh: limited): what it reads must be exported. A fix: the
# install's "logs kept" step had no RESULTS and kept nothing
export BUNDLE RESULTS
# shellcheck source=steps.sh
. "$BUNDLE/steps.sh"
# The core's packages (fresh.py: build-kit/package.py --core), every wheel stamped with one release: what the areas
# install, as a person does (its wheel, with --find-links "$CORE" and its constraints). Its code is beside them, for
# the tests area (hiroleague-code/).
CORE="$BUNDLE/hiroleague"
CORE_VERSION="$(tr -d '[:space:]' <"$CORE/VERSION")"
CORE_WHEEL="$(ls "$CORE"/hiroleague-"$CORE_VERSION"-*.whl)"
CORE_CODE="$BUNDLE/hiroleague-code"
export CORE CORE_VERSION CORE_WHEEL CORE_CODE
: >"$STEPS_FILE"
echo started >"$RESULTS/started"

# The package cache (fresh.py, unless --fresh): uv's machine-wide settings, which every uv here obeys (the person's,
# the service's, the core's own for apps), point at Simone's cache. The only difference from a person's machine.
use_cache() {  # index pythons
  sudo mkdir -p /etc/uv &&
    printf 'python-install-mirror = "%s"\n\n[[index]]\nurl = "%s"\ndefault = true\n' "$2" "$1" | sudo tee /etc/uv/uv.toml
}
# The pinned downloads (fresh.py, unless --fresh): Caddy, in the machine's downloads folder, where the core looks first
preload() {  # folder
  sudo mkdir -p /opt/hiroleague/cache/downloads && sudo cp "$1"/* /opt/hiroleague/cache/downloads/ &&
    ls -l /opt/hiroleague/cache/downloads
}
export -f use_cache preload

if probe "$BUNDLE"; then
  ready=yes
  if [ -f "$BUNDLE/CACHE" ]; then
    read -r CACHE_INDEX CACHE_PYTHONS < <(tr -d '\r' <"$BUNDLE/CACHE")  # never a \r into uv's settings
    check "uv set to the package cache" 60 use_cache "$CACHE_INDEX" "$CACHE_PYTHONS" || ready=no
    # How long uv waits for a download's next bytes (30 s when not set), for every step's process: with several
    # machines downloading at once the cache's workers are all busy, and a small file waited past 30 s on Windows.
    # The value the Macs' areas set
    export UV_HTTP_TIMEOUT=1800
  fi
  if [ -d "$BUNDLE/downloads/linux" ]; then
    check "the pinned downloads in place" 60 preload "$BUNDLE/downloads/linux" || ready=no
  fi
  if [ "$ready" = yes ]; then
    IFS=',' read -r -a picked <<<"$AREAS"
    for a in "${picked[@]}"; do
      area "$a"
      # shellcheck source=/dev/null
      . "$BUNDLE/areas/$a/linux.sh"
    done
  fi
fi
echo "done" >"$RESULTS/finished"
