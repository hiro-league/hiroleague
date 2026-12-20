#!/usr/bin/env bash
# One run on the macOS test VM, started by fresh.py (aicam's docs/macos-test-vm.md; never on a Mac anyone uses), in
# two parts with a restart of the Mac between them when an area asks for one (one restart a run):
#   run-mac.sh <bundle> <results> <areas>           the probe (the machine itself: steps.sh), the machine set up for the
#                                                   run (the package cache, an Intel Mac's settings, the pinned
#                                                   downloads), then each area picked, in order (areas/<area>/mac.sh);
#                                                   an area that wants the Mac restarted writes its name in
#                                                   <results>/restart, and the run stops there for it
#   run-mac.sh <bundle> <results> <areas> restart   after fresh.py restarted the Mac: that area's part after it, then
#                                                   the areas that follow it
#
# The bundle is fresh.py's (hiroleague/, hiroleague-code/, hello/, areas/). Each step's output goes to
# <results>/logs/NN-<step>.log and its line to <results>/steps.txt (steps.sh), kept across the restart; fresh.py writes the result from them.
# <results>/finished says the run reached its end. The person has sudo without a password (the only shortcut).
set -u
BUNDLE="$1"
RESULTS="$2"
AREAS="$3"
PART="${4:-path}"
HOME_DIR="/Library/Application Support/HiroLeague"
export PATH="$HOME/.local/bin:$PATH"
export PYTHONIOENCODING=utf-8 COLUMNS=160 NO_COLOR=1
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

# An Intel Mac (the test VM): the core's and CodeHiro's locks fork for it (torch, onnxruntime and cryptography's last
# Intel builds), so it installs as a person's does. What the test still sets there: uv never builds cryptography (below),
# and the upgrade area's release, whose pins have no fork, takes those builds as overrides.
INTEL=no
[ "$(uname -m)" = x86_64 ] && INTEL=yes

# The package cache (fresh.py, unless --fresh): uv's machine-wide settings, which every uv here obeys (the person's,
# the service's, the core's own for apps), point at Simone's cache. The only difference from a person's machine.
# cryptography 49 and later have no Intel build, and building one needs Xcode: a channel the core installs resolves
# its own versions, so on an Intel Mac every uv here is told never to build cryptography (it takes 48, the last
# Intel build; Hello pins that one itself: build-kit/test-app).
uv_settings() {  # index pythons intel (index empty: no cache)
  sudo mkdir -p /etc/uv || return 1
  {
    [ "$3" = yes ] && printf 'no-build-package = ["cryptography"]\n'
    [ -n "$1" ] && printf 'python-install-mirror = "%s"\n\n[[index]]\nurl = "%s"\ndefault = true\n' "$2" "$1"
  } | sudo tee /etc/uv/uv.toml
}
# The pinned downloads (fresh.py, unless --fresh): Caddy, in the machine's downloads folder, where the core looks first
preload() {  # folder
  sudo mkdir -p "$HOME_DIR/cache/downloads" && sudo cp "$1"/* "$HOME_DIR/cache/downloads/" && ls -l "$HOME_DIR/cache/downloads"
}
export -f uv_settings preload
export HOME_DIR

IFS=',' read -r -a picked <<<"$AREAS"
ready=yes
asked=""  # after the restart: the area that asked for it
if [ "$PART" = path ]; then
  : >"$STEPS_FILE"
  echo started >"$RESULTS/started"
  if probe "$BUNDLE"; then
    CACHE_INDEX="" CACHE_PYTHONS=""
    [ -f "$BUNDLE/CACHE" ] && read -r CACHE_INDEX CACHE_PYTHONS < <(tr -d '\r' <"$BUNDLE/CACHE")  # never a \r in uv's settings
    if [ -n "$CACHE_INDEX" ] || [ "$INTEL" = yes ]; then
      check "uv set for this Mac" 60 uv_settings "$CACHE_INDEX" "$CACHE_PYTHONS" "$INTEL" || ready=no
    fi
    if [ -d "$BUNDLE/downloads/mac" ]; then
      check "the pinned downloads in place" 60 preload "$BUNDLE/downloads/mac" || ready=no
    fi
  else
    ready=no
  fi
else
  asked="$(cat "$RESULTS/restart")"
fi

# The areas, in order. A fix: an area that asks for the restart gets it before the next area runs. The restart came
# after every area, and the next one starts by taking the core away (areas/core.sh), so install's part after it
# looked for a core that was gone.
if [ "$ready" = yes ]; then
  for a in "${picked[@]}"; do
    [ -z "$asked" ] || [ "$a" = "$asked" ] || continue  # it ran before the restart
    area "$a"
    # shellcheck source=/dev/null
    . "$BUNDLE/areas/$a/mac.sh"
    if [ -n "$asked" ]; then  # its part after the restart is done: the areas that follow run from their start
      asked=""
      PART=path
    elif grep -qx "$a" "$RESULTS/restart" 2>/dev/null; then
      exit 0  # fresh.py restarts the Mac, then runs this script again with `restart`
    fi
  done
fi
echo "done" >"$RESULTS/finished"
