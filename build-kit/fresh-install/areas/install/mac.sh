#!/usr/bin/env bash
# The install area on the Mac (sourced by run-mac.sh, on steps.sh), in two parts with a restart of the Mac between
# them ($PART):
#   path      uv, the core, `hiro service install` (a LaunchDaemon), the core's own account (checks.sh), Hello's install, its three upgrades and its
#             removal, WhatsApp's install, upgrade and removal, the phones' channel refused, the core's LAN name, the
#             logs read for problems, what every system checks once the service runs (checks.sh); then it asks for
#             the restart
#   restart   after fresh.py restarted the Mac: the core is back by itself, at its name
# Each step has its time limit; the steps every other one needs (uv, the core, the service) skip the rest when they
# fail. macOS's /usr/bin/python3 asks to install Xcode's tools, so the checks use uv's Python (PY).
NAME="${HIRO_FRESH_NAME:?the runner names the core: machines.py}"  # the core's own name, the machine's: <name>.local
export LABEL="com.hiroleague.hiro"
SERVICE_LOG="$HOME_DIR/logs/hiro.log"
export UV_HTTP_TIMEOUT=1800  # the cache answers a first download only once it has it all

PY() { uv run --no-project --python 3.12 python "$@"; }

# hello_is <version>: the core's installs list says Hello runs at that version
hello_is() {
  hiro extension list --json 2>/dev/null | PY -c '
import json, sys
rows = [r for r in json.load(sys.stdin)["installs"] if r["key"] == "example.hello"]
want = sys.argv[1]
ok = (not rows) if want == "gone" else bool(rows) and rows[0]["version"] == want and rows[0]["running"] is True
print(rows)
sys.exit(0 if ok else 1)' "$1"
}

service_pid() { sudo launchctl print "system/$LABEL" | awk '/^\tpid = / {print $3}'; }

service_runs_once() {  # running, and launchd started it once since the Mac booted (no restarts)
  sudo launchctl print "system/$LABEL" | tee /dev/stderr | grep -q "state = running" &&
    [ "$(sudo launchctl print "system/$LABEL" | awk '/^\truns = / {print $3}')" = 1 ]
}

core_is_back() {  # running as a new process, started once since the boot
  local before now
  before=$(cat "$RESULTS/pid-before-restart")
  now=$(service_pid)
  echo "pid $now, before the restart $before"
  service_runs_once && [ -n "$now" ] && [ "$now" != "$before" ]
}
export -f PY hello_is service_pid service_runs_once core_is_back

# The service stopped and started by launchd (checks.sh): a TERM ends it with 0, which KeepAlive leaves stopped
core_stop() {
  sudo launchctl kill TERM "system/$LABEL" || return 1
  local deadline=$((SECONDS + 60))
  while sudo launchctl print "system/$LABEL" | grep -q "state = running"; do
    [ $SECONDS -lt $deadline ] || { echo "still running after 60 s"; return 1; }
    sleep 1
  done
  echo "stopped"
}
core_start() { sudo launchctl kickstart "system/$LABEL" && core_ready; }
export -f core_stop core_start

# An install that stops keeps its logs for a look, in results/logs/install-stopped: the service's log folder (what the
# server prints before its own log file is open), the front door's, and each workspace's logs folder. A fix: the lab
# kept no log when an install stopped.
save_logs() {  # fails when it kept nothing (a fix: a step that kept nothing passed)
  local to="${RESULTS:?no results folder to keep the logs in}/logs/install-stopped" d dest kept=0
  mkdir -p "$to" || return 1
  # The core's data is its own account's, in the Hiro home: listed by root (a fix, Ground B phase 13: it was in the
  # person's Library)
  local found=("$HOME_DIR/logs" "$HOME_DIR/caddy/logs")
  while IFS= read -r d; do found+=("$d"); done < <(sudo sh -c 'ls -d "$1"/data/workspaces/*/logs 2>/dev/null' sh "$HOME_DIR")
  for d in "${found[@]}"; do
    sudo test -d "$d" || { echo "none at $d"; continue; }
    case "$d" in
      "$HOME_DIR/logs") dest="$to/service" ;;
      "$HOME_DIR/caddy/logs") dest="$to/caddy" ;;
      *) dest="$to/workspace-$(basename "$(dirname "$d")")" ;;
    esac
    mkdir -p "$dest" && sudo cp -R "$d/." "$dest/" && sudo chown -R "$(id -un)" "$dest" && echo "kept $d" \
      && kept=$((kept + 1))
  done
  echo "kept $kept"
  [ "$kept" -gt 0 ]
}
export -f save_logs
keep_logs() {  # always runs, past the gate that skips the rest of the area
  local why="$SKIP_WHY"
  SKIP_WHY=""
  check "the logs kept for a look" 300 save_logs
  SKIP_WHY="$why"
}
# shellcheck source=checks.sh
. "$BUNDLE/areas/install/checks.sh"

lan_name_checks() {
  # macOS's own resolver asks mDNS for a .local name, as any program on the Mac would
  check "$NAME.local resolves$1" 60 sh -c "dscacheutil -q host -a name $NAME.local | grep ip_address"
  check "front door answers $NAME.local$1" 60 sh -c "curl -s -o /dev/null -w '%{http_code}' --resolve $NAME.local:80:127.0.0.1 http://$NAME.local/ | grep -E '^[23]'"
}

if [ "$PART" = path ]; then
  HELLO="$BUNDLE/hello"
  group "The core"
  step "uv" ok "" 600 sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
  step "core (uv tool install)" ok "" 3600 uv tool install --python 3.12 --find-links "$CORE" \
    --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" \
    || gate "the core didn't install"
  check "the core says its packages' version" 60 sh -c '[ "$("$(uv tool dir)/hiroleague/bin/python" -c "import hirocli; print(hirocli.__version__)")" = "$CORE_VERSION" ]'
  # As a person does: `hiro service install` says to run it again through sudo, with its full path
  step "service install (asks for sudo)" fails "needs root" 300 hiro service install --name "$NAME"
  step "service install" ok "" 900 sudo "$(command -v hiro)" service install --name "$NAME" \
    || [ -n "$SKIP_WHY" ] || { gate "the service didn't install"; keep_logs; }
  [ -n "$SKIP_WHY" ] || sleep 60  # a service that fails at start restarts in this time
  check "service still runs after 60 s" 60 service_runs_once
  # The core under its own account; from here `hiro` is the person's at their next sign-in (checks.sh)
  account_checks

  group "Hello"
  step "Hello 0.1.0 install" ok "it runs and is paired" 900 hiro extension install "$HELLO/example_hello-0.1.0-py3-none-any.whl" --approve
  check "Hello runs 0.1.0" 120 hello_is 0.1.0
  step "Hello 0.1.3 (goes back)" fails "" 900 hiro extension upgrade example.hello "$HELLO/example_hello-0.1.3-py3-none-any.whl"
  check "Hello back on 0.1.0" 120 hello_is 0.1.0
  step "Hello 0.1.2 (stays)" fails "" 900 hiro extension upgrade example.hello "$HELLO/example_hello-0.1.2-py3-none-any.whl"
  check "Hello still on 0.1.0" 120 hello_is 0.1.0
  step "Hello 0.1.1 (upgrades)" ok "" 900 hiro extension upgrade example.hello "$HELLO/example_hello-0.1.1-py3-none-any.whl"
  check "Hello runs 0.1.1" 120 hello_is 0.1.1
  step "Hello remove --purge" ok "Removed" 600 hiro extension remove example.hello --purge --yes
  check "Hello gone" 120 hello_is gone

  group "The channels"
  step "WhatsApp install" ok "Installed" 1800 hiro extension install whatsapp
  step "WhatsApp upgrade" ok "Upgraded" 1800 hiro extension upgrade whatsapp
  step "WhatsApp remove" ok "Removed" 600 hiro extension remove whatsapp
  step "devices refused" fails "comes with the core" 300 hiro extension install devices

  group "The LAN name"
  check "core announces its address" 120 sh -c 'hiro logs search "announcing on" --json | grep -m1 "announcing on"'
  lan_name_checks ""
  group "The logs"
  check "problems in the logs" 300 sh -c "hiro logs problems --since 2h --json | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' problems"
  check "service log has no error" 300 sh -c "sudo cat '$SERVICE_LOG' | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' service"
  # What every system checks once the service runs (after the log read: these cause warnings on purpose)
  shared_checks
  if [ -z "$SKIP_WHY" ]; then
    service_pid >"$RESULTS/pid-before-restart"
    # The path ends with a restart of the Mac: fresh.py does it, then the part below, before any other area
    echo install >>"$RESULTS/restart"
  fi
else
  # --- after the restart: launchd started the core by itself (RunAtLoad), as a new process, and it serves its name
  sleep 45  # SSH answers before the core has announced its name
  group "After the restart"
  # A fix: with no core back, the log read below had nothing to read and passed
  check "core back after the restart" 120 core_is_back || { gate "the core didn't come back after the restart"; keep_logs; }
  lan_name_checks " after the restart"
  check "https answers after the restart" 60 https serves  # the area left it on
  # From the boot exactly (an ISO time): the first part's problems stay its own step's. kern.boottime reads
  # "{ sec = 1796594169, usec = 812345 } ...": its seconds, never the usec a greedy match finds (1970 read everything)
  BOOT=$(date -u -r "$(sysctl -n kern.boottime | sed -E 's/^\{ sec = ([0-9]+),.*/\1/')" '+%Y-%m-%dT%H:%M:%SZ')
  check "no new problems after the restart" 300 sh -c "hiro logs problems --since $BOOT --json | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' problems"
fi
