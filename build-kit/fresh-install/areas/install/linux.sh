#!/usr/bin/env bash
# The install area on a Linux machine (sourced by run-linux.sh, on steps.sh): uv, the core, `hiro service install`,
# the core's own account, its owners and sudo lines (checks.sh), Hello's install, its own account and rights, its three upgrades and its removal, WhatsApp's install, upgrade and
# removal, the phones' channel refused, the core's LAN name, the service's own log read for problems, then what every
# system checks once the service runs (checks.sh: the control port, changes through the core and by themselves,
# another account, a setting kept, a part that keeps stopping). Each step has its time limit; the steps every other
# one needs (uv, the core, the service) skip the rest of the area when they fail.
NAME="${HIRO_FRESH_NAME:?the runner names the core: machines.py}"  # the core's own name, the machine's: <name>.local
HELLO="$BUNDLE/hello"

# hello_is <version>: the core's installs list says Hello runs at that version
hello_is() {
  hiro extension list --json 2>/dev/null | python3 -c '
import json, sys
rows = [r for r in json.load(sys.stdin)["installs"] if r["key"] == "example.hello"]
want = sys.argv[1]
ok = (not rows) if want == "gone" else bool(rows) and rows[0]["version"] == want and rows[0]["running"] is True
print(rows)
sys.exit(0 if ok else 1)' "$1"
}
export -f hello_is
# shellcheck source=checks.sh
. "$BUNDLE/areas/install/checks.sh"

# The service stopped and started by systemd, as a person does (checks.sh)
core_stop() { sudo systemctl stop hiro && ! systemctl is-active hiro; }
core_start() { sudo systemctl start hiro && core_ready; }
export -f core_stop core_start

# An install that stops keeps its logs for a look, in results/logs/install-stopped: the core's and the front door's
# journals, and each workspace's logs folder. A fix: the lab kept no log when an install stopped.
save_logs() {  # fails when it kept nothing (a fix: with no RESULTS it kept nothing and still passed)
  local to="${RESULTS:?no results folder to keep the logs in}/logs/install-stopped" d dest kept=0
  mkdir -p "$to" || return 1
  if sudo journalctl -u hiro -u hiro-caddy --no-pager >"$to/journal-hiro-and-caddy.txt" 2>&1 \
      && grep -qv '^-- No entries --$' "$to/journal-hiro-and-caddy.txt"; then
    echo "the journal of hiro and hiro-caddy: $(wc -l <"$to/journal-hiro-and-caddy.txt") lines"
    kept=$((kept + 1))
  else
    echo "no journal of hiro and hiro-caddy"
  fi
  # The core's data is its own account's: listed by root (a fix, Ground B phase 13: it was in the person's folder)
  for d in $(sudo sh -c 'ls -d /opt/hiroleague/data/workspaces/*/logs 2>/dev/null'); do
    dest="$to/workspace-$(basename "$(dirname "$d")")"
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

# Hello's own account and its folder (the design's §8: an app never in the core's group, its data shared by ACL)
APP=hiro-example-hello
APP_DATA=/opt/hiroleague/apps/example.hello/data
export APP APP_DATA
core_account() { systemctl show hiro -p User --value; }

app_unit_is_its_own() {  # the unit runs as the app's account, in its own group
  local u
  u="$(systemctl show "$APP" -p User -p Group)"
  echo "$u"
  printf '%s
' "$u" | grep -qx "User=$APP" && printf '%s
' "$u" | grep -qx "Group=$APP"
}

app_only_in_its_group() { id "$APP"; [ "$(id -Gn "$APP")" = "$APP" ]; }

app_data_shared() {  # setgid in the app's group, and an ACL giving the core's account rwx (access and default)
  local mode group core
  read -r mode group < <(stat -c '%A %G' "$APP_DATA")
  core="$(core_account)"
  echo "$APP_DATA: $mode $group; the core runs as $core"
  [ "$group" = "$APP" ] && [ "${mode:6:1}" = s ] && state acl "$APP_DATA" "$(id -u "$core")"
}

app_writes_refused() {  # as the app's account: no write in the core's program, its data, workspace, channels, Caddy's
  local ws f bad=0
  ws="$(state workspace)" || return 1
  for f in /opt/hiroleague/releases /opt/hiroleague/data "$ws" /opt/hiroleague/channels /opt/hiroleague/caddy; do
    sudo test -d "$f" || { echo "no folder $f"; bad=1; continue; }  # root looks: the workspace is the hiro group's
    if sudo -u "$APP" touch "$f/.lab-app-write" 2>&1; then
      echo "WROTE in $f"; rm -f "$f/.lab-app-write"; bad=1
    else
      echo "refused in $f"
    fi
  done
  signed_in test -s "$ws/run/control.token" || { echo "no control token at $ws/run"; bad=1; }
  if sudo -u "$APP" cat "$ws/run/control.token" >/dev/null 2>&1; then echo "READ the control token"; bad=1; else
    echo "the control token is unreadable"; fi
  return $bad
}

both_write_app_data() {  # the core's account and the app's each make a file in the app's data and add to the other's
  local core
  core="$(core_account)"
  sudo -u "$core" sh -c 'echo core >"$1/.lab-core"' sh "$APP_DATA" &&
    sudo -u "$APP" sh -c 'echo app >"$1/.lab-app" && echo app >>"$1/.lab-core"' sh "$APP_DATA" &&
    sudo -u "$core" sh -c 'echo core >>"$1/.lab-app"' sh "$APP_DATA" &&
    sudo ls -la "$APP_DATA" && sudo cat "$APP_DATA/.lab-core" "$APP_DATA/.lab-app"
  local ok=$?
  sudo rm -f "$APP_DATA/.lab-core" "$APP_DATA/.lab-app"
  return $ok
}
export -f core_account app_unit_is_its_own app_only_in_its_group app_data_shared app_writes_refused both_write_app_data

group "The core"
step "uv" ok "" 600 sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
# The documented Linux install: the processor-only torch (uv's torch backend), never PyPI's with NVIDIA's ~2 GB
step "core (uv tool install)" ok "" 3600 uv tool install --python 3.12 --torch-backend cpu \
  --find-links "$CORE" --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" \
  || gate "the core didn't install"
check "the core says its packages' version" 60 sh -c '[ "$("$(uv tool dir)/hiroleague/bin/python" -c "import hirocli; print(hirocli.__version__)")" = "$CORE_VERSION" ]'
check "torch is the processor-only build" 120 sh -c '"$(uv tool dir)/hiroleague/bin/python" -c "import torch, sys; sys.exit(not torch.__version__.endswith(\"+cpu\"))" && ! ls -d "$(uv tool dir)"/hiroleague/lib/python3.12/site-packages/nvidia* >/dev/null 2>&1'
# As a person does: `hiro service install` says to run it again through sudo, with its full path
step "service install (asks for sudo)" fails "needs root" 300 hiro service install --name "$NAME"
step "service install" ok "" 900 sudo "$(command -v hiro)" service install --name "$NAME" \
  || [ -n "$SKIP_WHY" ] || { gate "the service didn't install"; keep_logs; }
[ -n "$SKIP_WHY" ] || sleep 60  # a service that fails at start restarts in this time
check "service still runs after 60 s" 60 sh -c 'systemctl is-active hiro && [ "$(systemctl show hiro -p NRestarts --value)" = 0 ]'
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
check "Hello's unit runs as its own account" 60 app_unit_is_its_own
check "Hello's account only in its own group" 60 app_only_in_its_group
check "Hello's data: setgid, the core's ACL" 60 app_data_shared
check "Hello can't write the core's folders" 60 app_writes_refused
check "the core and Hello both write its data" 60 both_write_app_data
step "Hello remove --purge" ok "Removed" 600 hiro extension remove example.hello --purge --yes
check "Hello gone" 120 hello_is gone

group "The channels"
step "WhatsApp install" ok "Installed" 1800 hiro extension install whatsapp
# The service's channels live in the Hiro home, never as the service account's own uv tools
check "WhatsApp is in the Hiro home" 60 sh -c 'test -x /opt/hiroleague/channels/bin/hiro-channel-whatsapp && ! test -e "$(uv tool dir)/hiro-channel-whatsapp"'
step "WhatsApp upgrade" ok "Upgraded" 1800 hiro extension upgrade whatsapp
step "WhatsApp remove" ok "Removed" 600 hiro extension remove whatsapp
check "WhatsApp left the Hiro home" 60 sh -c '! test -e /opt/hiroleague/channels/tools/hiro-channel-whatsapp'
step "devices refused" fails "comes with the core" 300 hiro extension install devices

group "The LAN name"
check "core announces its address" 120 sh -c 'hiro logs search "announcing on" --json | grep -m1 "announcing on"'
# avahi's own resolver asks the LAN as any other machine would (getent would need nss-mdns, which the core never uses)
check "$NAME.local resolves" 60 sh -c "command -v avahi-resolve >/dev/null || { echo 'avahi isn'\''t installed: nothing announces the name'; exit 1; }; avahi-resolve -4 -n $NAME.local | grep ."
check "front door answers $NAME.local" 60 sh -c "curl -s -o /dev/null -w '%{http_code}' --resolve $NAME.local:80:127.0.0.1 http://$NAME.local/ | grep -E '^[23]'"
group "The logs"
check "problems in the logs" 300 sh -c "hiro logs problems --since 2h --json | python3 '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo journalctl -u hiro --no-pager | python3 '$BUNDLE/read_logs.py' service"

# What every system checks once the service runs (after the log read: these cause warnings on purpose)
shared_checks
