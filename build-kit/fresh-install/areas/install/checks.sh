#!/usr/bin/env bash
# What the install area checks on Linux and the Mac alike once the service runs (sourced by linux.sh and mac.sh, on
# steps.sh): the control port and its token, the changes a command makes through the running core and by itself when
# it is stopped, another account refused, a setting kept, a part that keeps stopping. These come after the area's own
# log read, since they cause warnings on purpose (refused calls, a part killed). What they read of the install is
# state.py's, with the core's own Python.
#
# Sourced near the area's start (its helpers: `state`, read with the core's Python, serves the area's own checks too);
# the area calls shared_checks at its end. Each system's script defines, exported:
#   core_stop    the service stopped, by its service manager
#   core_start   the service started again, by its service manager, and answering its port (core_ready)
STATE="$BUNDLE/areas/install/state.py"
export STATE

core_py() { "$(uv tool dir)/hiroleague/bin/python" "$@"; }
state() { core_py "$STATE" "$@"; }
core_ready() { state ready 120; }

# through_core <command...>: the running core made the change (its one writer). Its sign is the command's own line,
# "A command's tool run by the running core — its one writer" (domain/workspace_server_client.py), matched on "by the
# running core", the words it kept: the core gives no other sign of where a tool ran. A fix: the check looked for
# "made by the running core", and every change failed once the line was reworded (Ground B phase 9).
through_core() {
  local out code
  out="$("$@" 2>&1)"; code=$?
  echo "$out"; echo "exit $code"
  [ $code -eq 0 ] && echo "$out" | tr -s ' \n' ' ' | grep -q "by the running core"
}

# by_itself <command...>: with the core stopped, the command made the change in its own process
by_itself() {
  local out code
  out="$("$@" 2>&1)"; code=$?
  echo "$out"; echo "exit $code"
  [ $code -eq 0 ] && ! echo "$out" | grep -qi "running core"
}

# refused_through_core <words> <command...>, refused_by_itself <words> <command...>: the command refused what it was
# asked, saying <words>, and exited non-zero, run by the running core or in its own process. A fix: revoking a device
# that doesn't exist exits 1 since Ground B phase 9 (a script must see nothing was revoked), and the check wanted 0.
refused_through_core() {
  local words="$1" out code
  shift
  out="$("$@" 2>&1)"; code=$?
  echo "$out"; echo "exit $code"
  out="$(echo "$out" | tr -s ' \n' ' ')"
  [ $code -ne 0 ] && echo "$out" | grep -qF "$words" && echo "$out" | grep -q "by the running core"
}
refused_by_itself() {
  local words="$1" out code
  shift
  out="$("$@" 2>&1)"; code=$?
  echo "$out"; echo "exit $code"
  out="$(echo "$out" | tr -s ' \n' ' ')"
  [ $code -ne 0 ] && echo "$out" | grep -qF "$words" && ! echo "$out" | grep -qi "running core"
}

# set_use <key>: an AI use pointed at a profile the install has (none when it has none)
set_use() {
  local p
  p="$(state profile)" || return 1
  echo "profile: ${p:-none}"
  hiro ai uses set "$1" ${p:+"$p"}
}

# uses_kept <key>...: each use still points at that profile
uses_kept() {
  local p
  p="$(state profile)" || return 1
  state uses "${p:--}" "$@"
}

# people_has <name>: the family list holds that person (a read: it runs in its own process either way). Echoed, never
# `tee /dev/stderr`: that opens the step's log again from its start and writes over what the step said before
people_has() {
  local out
  out="$(hiro people list 2>&1)"
  echo "$out"
  echo "$out" | tr -s ' \n' ' ' | grep -q "$1"
}
people_lacks() { ! people_has "$1"; }

# devices_pids: the devices part's processes the core started (a process whose parent is another of them is its
# child: a launcher's)
devices_pids() {
  ps axo pid=,ppid=,command= | awk '/hiro[-_]channel[-_]devices/ { parent[$1] = $2 }
    END { for (p in parent) if (!(parent[p] in parent)) print p }'
}

# devices_one <pid it must not be> <limit s>: the devices part's one process, once there is exactly one
devices_one() {
  local not="$1" deadline=$((SECONDS + $2)) p
  while [ $SECONDS -lt $deadline ]; do
    p="$(devices_pids)"
    if [ -n "$p" ] && [ "$(printf '%s\n' "$p" | wc -l | tr -d ' ')" = 1 ] && [ "$p" != "$not" ]; then
      echo "$p"
      return 0
    fi
    sleep 1
  done
  echo "devices processes: ${p:-none}" >&2
  return 1
}

# devices_killed_six: the devices part killed six times in a row: each time one new process, after a wait that
# doubles from 1 s (the five restarts allowed); after the sixth it is down: `hiro status` says so, no devices process
# runs before its next try (at the longest wait, 60 s), and the owner is told (the core's part-state story,
# core.part_state, named by its notice). The core never gives a part up: it keeps trying. A fix: the check waited for
# "gave up after", which the core no longer says (Ground B, "Messages reach people: parts never give up").
devices_killed_six() {
  local i pid new deadline words since stories
  since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  for i in 1 2 3 4 5 6; do
    pid="$(devices_one "" 60)" || { echo "no single devices process before kill $i"; return 1; }
    echo "kill $i: devices process $pid"
    # Its whole process group: the core starts each part in a session of its own
    kill -9 -- "-$pid" 2>/dev/null || kill -9 "$pid" || return 1
    [ $i = 6 ] && break
    new="$(devices_one "$pid" $((2 ** (i - 1) + 30)))" || { echo "no single new devices process after kill $i"; return 1; }
    echo "  started again: $new"
  done
  deadline=$((SECONDS + 30))
  while :; do
    words="$(hiro status 2>&1)"
    echo "$words" | tr -s ' \n' ' ' | grep -q "devices down" && break
    [ $SECONDS -lt $deadline ] || { echo "$words"; echo "hiro status never said devices is down"; return 1; }
    sleep 2
  done
  echo "$words"
  [ -z "$(devices_pids)" ] || { echo "a devices process runs while it is down: $(devices_pids)"; return 1; }
  deadline=$((SECONDS + 30))
  while :; do
    stories="$(hiro logs stories --since "$since" --name core.part_state --json 2>&1)"
    echo "$stories" | grep -q '"name": *"core.part_state"' && break
    [ $SECONDS -lt $deadline ] || { echo "$stories"; echo "the owner wasn't told: no part-state story"; return 1; }
    sleep 2
  done
  echo "$stories"
}

# devices_back: a restart of Hiro starts the part again
devices_back() { core_stop && core_start && devices_one "" 60 && hiro status; }

export -f core_py state core_ready through_core by_itself refused_through_core refused_by_itself set_use uses_kept \
  people_has people_lacks devices_pids devices_one devices_killed_six devices_back

# other_account <words to see>: a second account that reaches the data folder but not the workspace in it (the
# core's account's only, 0700), its `hiro people add` refused in words, exit non-zero, nothing written. A throwaway
# account of this throwaway machine (its password made here, never kept), in the core's own group (the Mac's staff,
# as every account there); the folders from the home down to the data are opened to that group for the check (a home
# may be 0700: Debian's new accounts, the Mac's Library), then put back
other_account() {
  local data hiro out code dirs=() modes=() d i ok=0
  data="$(state data-dir)" || return 1
  hiro="$(command -v hiro)"
  if [ "$(uname -s)" = Darwin ]; then
    sudo sysadminctl -addUser labother -password "lab-$(od -An -N9 -tx1 /dev/urandom | tr -d ' \n')" 2>&1 || return 1
  else
    sudo useradd -m -G "$(id -gn)" labother || return 1
  fi
  d="$data"
  while [ "$d" != "$HOME" ] && [ "$d" != / ]; do dirs+=("$d"); d="$(dirname "$d")"; done
  dirs+=("$HOME")
  for d in "${dirs[@]}"; do modes+=("$(stat -c %a "$d" 2>/dev/null || stat -f %Lp "$d")"); done
  chmod g+rx "${dirs[@]}" || return 1
  ls -ld "${dirs[@]}" "$(state workspace)/run/control.token" 2>&1
  echo "\$ (as labother) HIRO_DATA_DIR=$data hiro people add LabOther --role adult"
  out="$(sudo -H -u labother env HIRO_DATA_DIR="$data" sh -c 'cd / && "$0" people add LabOther --role adult' "$hiro" 2>&1)"
  code=$?
  echo "$out"; echo "exit $code"
  [ $code -ne 0 ] || { echo "it didn't fail"; ok=1; }
  echo "$out" | tr -s ' \n' ' ' | grep -q "$1" || { echo "no \"$1\" in its words"; ok=1; }
  people_lacks LabOther || { echo "Lab Other was written"; ok=1; }
  for i in "${!dirs[@]}"; do chmod "${modes[$i]}" "${dirs[$i]}"; done
  if [ "$(uname -s)" = Darwin ]; then
    sudo sysadminctl -deleteUser labother 2>&1 || echo "(the account stays: a throwaway machine)"
  else
    sudo userdel -r labother 2>&1
  fi
  return $ok
}
export -f other_account

# shared_checks: the groups every system runs once the service runs, after the area's log read
shared_checks() {
  group "The control port"
  check "no token: 401" 60 state port 401 none GET /status
  check "a wrong token: 401" 60 state port 401 wrong GET /status
  check "its token: 200" 60 state port 200 right GET /status
  check "setup link refused on the port: 403" 60 state port 403 right POST /invoke tool:setup_link

  group "Changes through the running core"
  step "people add" ok "" 120 through_core hiro people add LabRunning --role adult
  check "the person is there" 60 people_has LabRunning
  step "people remove" ok "" 120 through_core hiro people remove LabRunning
  check "the person is gone" 60 people_lacks LabRunning
  step "device revoke refused" ok "" 120 refused_through_core "Device not found" hiro device revoke lab-no-such-device
  step "channel enable" ok "" 120 through_core hiro channel enable devices
  step "AI use set" ok "" 120 through_core set_use lab:one
  step "a second AI use set" ok "" 120 through_core set_use lab:two
  check "both AI uses kept" 60 uses_kept lab:one lab:two

  group "Another account"
  check "refused: can't read the workspace" 300 other_account "can't read Hiro's workspace"

  group "Changes with the core stopped"
  step "stop the core" ok "" 120 core_stop || gate "the core didn't stop"
  step "people add, core stopped" ok "" 120 by_itself hiro people add LabStopped --role adult
  check "the person is there, core stopped" 60 people_has LabStopped
  step "people remove, core stopped" ok "" 120 by_itself hiro people remove LabStopped
  check "the person is gone, core stopped" 60 people_lacks LabStopped
  step "device revoke refused, core stopped" ok "" 120 refused_by_itself "Device not found" \
    hiro device revoke lab-no-such-device
  step "channel enable, core stopped" ok "" 120 by_itself hiro channel enable devices
  step "AI use set, core stopped" ok "" 120 by_itself set_use lab:three
  check "the three AI uses kept" 60 uses_kept lab:one lab:two lab:three
  step "start the core" ok "" 300 core_start || gate "the core didn't start again"
  check "the three AI uses kept after the start" 60 uses_kept lab:one lab:two lab:three
  check "the databases in WAL" 60 state wal

  group "A part that keeps stopping"
  check "devices killed six times: restarted, then down and the owner told" 300 devices_killed_six
  check "devices back after a restart of Hiro" 300 devices_back
}
