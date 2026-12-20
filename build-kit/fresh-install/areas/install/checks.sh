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
# The Hiro home (the Mac's runner names it: HOME_DIR), the core's own account and the program the service runs
HIRO_HOME="${HOME_DIR:-/opt/hiroleague}"
CORE_ACCOUNT=hiro
CORE_HIRO="$HIRO_HOME/current/bin/hiro"
export STATE HIRO_HOME CORE_ACCOUNT CORE_HIRO

# signed_in <command...>: the command as this account at its next sign-in, with the groups it has now (the install
# put it in the hiro group, which reads the core's data; this run's shell signed in before that). sudo to the same
# account takes its groups afresh. A real person signs in again instead (the install says so).
signed_in() { sudo -n -E -u "$(id -un)" env PATH="$PATH" "$@"; }

# use_next_sign_in: from here on, `hiro` is the person's own command as at their next sign-in (signed_in), for every
# step, the ones run through `sh -c` too: a wrapper first on the PATH. REAL_HIRO is the command itself.
use_next_sign_in() {
  local bin="$HOME/.lab-signed-in" real
  real="$(command -v hiro)" || return 1
  mkdir -p "$bin" || return 1
  printf '#!/bin/sh\nexec sudo -n -E -u "$(id -un)" env PATH="$PATH" "%s" "$@"\n' "$real" >"$bin/hiro" || return 1
  chmod +x "$bin/hiro" || return 1
  REAL_HIRO="$real"
  PATH="$bin:$PATH"
  export PATH REAL_HIRO
  hash -r
}

# as_core <hiro arguments...>: the core's own program, as the core's account, through the install's passwordless
# line: how an administrator works on the stopped core's data (the hiro group only reads it). From / : the person's
# folder may be closed to the core's account.
as_core() { (cd / && sudo -n -u "$CORE_ACCOUNT" "$CORE_HIRO" "$@"); }

core_py() { signed_in "$(uv tool dir)/hiroleague/bin/python" "$@"; }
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
set_use_as_core() {  # the same, by the core's own program as its account (the core stopped)
  local p
  p="$(state profile)" || return 1
  echo "profile: ${p:-none}"
  as_core ai uses set "$1" ${p:+"$p"}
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
# The same, by the core's own program as its account: with the core stopped, its databases are read that way too (the
# hiro group reads the files, but SQLite writes as it opens them)
people_has_as_core() {
  local out
  out="$(as_core people list 2>&1)"
  echo "$out"
  echo "$out" | tr -s ' 
' ' ' | grep -q "$1"
}
people_lacks_as_core() { ! people_has_as_core "$1"; }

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
    # As root: the part is the core's account's (Ground B, phase 13), and the person may not signal it
    sudo kill -9 -- "-$pid" 2>/dev/null || sudo kill -9 "$pid" || return 1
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

export -f signed_in as_core core_py state core_ready through_core by_itself refused_through_core refused_by_itself \
  set_use set_use_as_core uses_kept \
  people_has people_lacks people_has_as_core people_lacks_as_core devices_pids devices_one devices_killed_six devices_back

# other_account <words to see>: an account outside the hiro group runs the core's own program (readable by every
# account): its `hiro people add` is refused in words, exit non-zero, nothing written. A throwaway account of this
# throwaway machine (its password made here, never kept). A fix (Ground B, phase 13): the core ran as the person, and
# the check opened the person's folders to a second account in the person's group; the core's data is now its own
# account's and the hiro group's, so any other account is refused at the data folder.
other_account() {
  local out code ok=0
  if [ "$(uname -s)" = Darwin ]; then
    sudo sysadminctl -addUser labother -password "lab-$(od -An -N9 -tx1 /dev/urandom | tr -d ' \n')" 2>&1 || return 1
  else
    sudo useradd -m labother || return 1
  fi
  id labother
  echo "\$ (as labother) $CORE_HIRO people add LabOther --role adult"
  out="$(sudo -H -u labother sh -c 'cd / && "$0" people add LabOther --role adult' "$CORE_HIRO" 2>&1)"
  code=$?
  echo "$out"; echo "exit $code"
  [ $code -ne 0 ] || { echo "it didn't fail"; ok=1; }
  echo "$out" | tr -s ' \n' ' ' | grep -q "$1" || { echo "no \"$1\" in its words"; ok=1; }
  people_lacks LabOther || { echo "Lab Other was written"; ok=1; }
  if [ "$(uname -s)" = Darwin ]; then
    sudo sysadminctl -deleteUser labother 2>&1 || echo "(the account stays: a throwaway machine)"
  else
    sudo userdel -r labother 2>&1
  fi
  return $ok
}
export -f other_account

# The core under its own account (Ground B, phase 13): the install made the account, put the person in its group,
# gave the program to root and the data to the core, and wrote the passwordless lines

# mode_of <path>, owner_of <path>: a path's mode (octal) and owner, of the path itself (a link's own)
mode_of() { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }
owner_of() { stat -c %U "$1" 2>/dev/null || stat -f %Su "$1"; }

core_account_set() {  # the account, no login shell, its home the data folder; the service runs as it, naming that folder
  local data="$HIRO_HOME/data" shell home user env
  if [ "$(uname -s)" = Darwin ]; then
    dscl . -read "/Users/$CORE_ACCOUNT" UserShell NFSHomeDirectory IsHidden || return 1
    shell="$(dscl . -read "/Users/$CORE_ACCOUNT" UserShell | awk '{print $2}')"
    # A value with a space goes on a line of its own, under "NFSHomeDirectory:": the lines joined
    home="$(dscl . -read "/Users/$CORE_ACCOUNT" NFSHomeDirectory | tr '\n' ' ' | sed -e 's/^NFSHomeDirectory: *//' -e 's/ *$//')"
    user="$(plutil -extract UserName raw "/Library/LaunchDaemons/$LABEL.plist")"
    env="$(plutil -extract EnvironmentVariables.HIRO_DATA_DIR raw "/Library/LaunchDaemons/$LABEL.plist")"
  else
    getent passwd "$CORE_ACCOUNT" || return 1
    shell="$(getent passwd "$CORE_ACCOUNT" | cut -d: -f7)"
    home="$(getent passwd "$CORE_ACCOUNT" | cut -d: -f6)"
    user="$(systemctl show hiro -p User --value)"
    env="$(systemctl show hiro -p Environment --value | tr ' ' '\n' | sed -n 's/^HIRO_DATA_DIR=//p')"
  fi
  echo "shell $shell, home $home; the service runs as $user, HIRO_DATA_DIR $env"
  case "$shell" in */nologin|*/false) ;; *) echo "a login shell"; return 1 ;; esac
  [ "$home" = "$data" ] && [ "$user" = "$CORE_ACCOUNT" ] && [ "$env" = "$data" ]
}

owners_set() {  # the Hiro home, releases/, python/, bin/ and current are root's; data/ and channels/ the core's
  local bad=0 spec path who mode left
  for spec in ":root:755" "releases:root:755" "python:root:755" "bin:root:755" "data:$CORE_ACCOUNT:750" \
      "channels:$CORE_ACCOUNT:755"; do
    path="$HIRO_HOME/${spec%%:*}"; who="$(echo "$spec" | cut -d: -f2)"; mode="${spec##*:}"
    path="${path%/}"
    if ! sudo test -d "$path"; then echo "no folder $path"; bad=1; continue; fi
    echo "$path: $(sudo stat -c '%U:%G %a' "$path" 2>/dev/null || sudo stat -f '%Su:%Sg %Lp' "$path")"
    [ "$(sudo sh -c "stat -c %U '$path' 2>/dev/null || stat -f %Su '$path'")" = "$who" ] || { echo "  not $who's"; bad=1; }
    [ "$(sudo sh -c "stat -c %a '$path' 2>/dev/null || stat -f %Lp '$path'")" = "$mode" ] || { echo "  not $mode"; bad=1; }
    [ "$path" = "$HIRO_HOME" ] && continue
    left="$(sudo find "$path" ! -user "$who" -print 2>&1 | head -5)"
    [ -z "$left" ] || { echo "  not $who's inside: $left"; bad=1; }
  done
  echo "$HIRO_HOME/current -> $(readlink "$HIRO_HOME/current"), the link $(owner_of "$HIRO_HOME/current")'s"
  [ "$(owner_of "$HIRO_HOME/current")" = root ] || { echo "  the link isn't root's"; bad=1; }
  return $bad
}

core_cant_write_program() {  # nothing the administrator step runs is writable by the core's account
  local f bad=0
  for f in "$HIRO_HOME" "$HIRO_HOME/releases" "$HIRO_HOME/bin" "$HIRO_HOME/current/bin" "$HIRO_HOME/python"; do
    if sudo -u "$CORE_ACCOUNT" touch "$f/.lab-core-write" 2>/dev/null; then
      echo "WROTE in $f"; sudo rm -f "$f/.lab-core-write"; bad=1
    else
      echo "refused in $f"
    fi
  done
  return $bad
}

sudo_lines_set() {  # one file of the install's own, root's, 0440, that visudo accepts, holding the passwordless lines
  local f=/etc/sudoers.d/hiro me
  me="$(id -un)"
  sudo test -f "$f" || { echo "no $f"; return 1; }
  echo "$f: $(sudo sh -c "stat -c '%U %a' $f 2>/dev/null || stat -f '%Su %Lp' $f")"
  sudo cat "$f"
  sudo visudo -cf "$f" || return 1
  [ "$(sudo sh -c "stat -c %a $f 2>/dev/null || stat -f %Lp $f")" = 440 ] || { echo "not 0440"; return 1; }
  sudo grep -q "$me" "$f" || { echo "$me isn't named"; return 1; }
  sudo -l -U "$me" | grep -F "current/bin/hiro" || { echo "no line for the core's program"; return 1; }
}

person_in_group() {  # the installing person is in the hiro group (it reaches a shell at the next sign-in)
  if [ "$(uname -s)" = Darwin ]; then
    dseditgroup -o checkmember -m "$(id -un)" "$CORE_ACCOUNT"
  else
    getent group "$CORE_ACCOUNT" && getent group "$CORE_ACCOUNT" | cut -d: -f4 | tr ',' '\n' | grep -qx "$(id -un)"
  fi
}

# not_yet_signed_in: before the next sign-in (this run's shell, without the group), the person's hiro says it reads
# the core's data from their next sign-in. Linux only: the Mac may give the group to a running shell.
not_yet_signed_in() {
  local out code
  id -Gn | tr ' ' '\n' | grep -qx "$CORE_ACCOUNT" && { echo "this shell has the hiro group already"; return 1; }
  out="$(hiro people list 2>&1)"; code=$?
  echo "$out"; echo "exit $code"
  [ $code -ne 0 ] && echo "$out" | tr -s ' \n' ' ' | grep -q "next sign-in"
}

# persons_own: the install ran the person's own copy of Hiro through sudo, and left nothing of root's in it, nor in
# their uv cache (a folder of root's there stops their own upgrade and removal)
persons_own() {
  local folder left bad=0
  for folder in "$(uv tool dir)/hiroleague" "$(uv cache dir)"; do
    [ -d "$folder" ] || { echo "no folder $folder"; bad=1; continue; }
    left="$(find "$folder" -user root | wc -l | tr -d ' ')"
    echo "$folder: $left of root's"
    [ "$left" = 0 ] || { find "$folder" -user root | head -5; bad=1; }
  done
  return $bad
}

# own_upgrade: the person's copy upgraded without sudo, with `hiro upgrade`'s own command (as the upgrade area does)
own_upgrade() {
  local torch=()
  [ "$(uname -s)" = Darwin ] || torch=(--torch-backend cpu)
  uv tool install --upgrade --reinstall --python 3.12 ${torch[@]+"${torch[@]}"} --find-links "$CORE" \
    --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" && "$(uv tool dir)/hiroleague/bin/hiro" --help >/dev/null
}
export -f mode_of owner_of core_account_set owners_set core_cant_write_program sudo_lines_set person_in_group \
  not_yet_signed_in use_next_sign_in persons_own own_upgrade

# account_checks: after the service install, before anything reads the core's data; then `hiro` is the person's at
# their next sign-in (use_next_sign_in)
account_checks() {
  group "The core's own account"
  check "the service runs as the core's account" 60 core_account_set
  check "the program root's, the data the core's" 300 owners_set
  check "the core can't write its program" 60 core_cant_write_program
  check "the passwordless lines in place" 60 sudo_lines_set
  check "this person is in the hiro group" 60 person_in_group
  [ "$(uname -s)" = Darwin ] || check "before the next sign-in: the words say so" 120 not_yet_signed_in
  check "nothing of root's in the person's copy" 120 persons_own
  step "the person's copy upgraded, no sudo" ok "" 3600 own_upgrade
  use_next_sign_in || gate "the person's hiro couldn't be wrapped"
}

# https <what...>: https on the core's name, asked as a device set up for it asks (https.py), with the core's Python
https() { "$(uv tool dir)/hiroleague/bin/python" "$BUNDLE/areas/install/https.py" "$NAME" "$@"; }
export NAME
export -f https

# https_checks: on, off, on again with the same certificate, removed, and on once more with a new one. It ends on: the
# next area takes this core away, and looks for a key left behind (core.sh, clear_core)
https_checks() {
  local first="$RESULTS/hiro-first.crt"
  group "Https"
  check "http alone until it is turned on" 60 https closed
  step "https on" ok "Https is on" 120 through_core hiro https on
  check "https answers, Hiro's certificate trusted" 60 https serves
  check "the certificate a device downloads" 60 https file "$first"
  step "https off" ok "Https is off" 120 through_core hiro https off
  check "an https link goes on to http" 60 https goes-on "$first"
  step "https on again" ok "" 120 through_core hiro https on
  check "https answers again" 60 https serves
  check "the devices stay set up: the same certificate" 60 https same "$first"
  step "https remove" ok "The certificate is removed" 120 through_core hiro https remove --yes
  check "https is closed, its certificate gone" 60 https closed
  check "no https folder left" 60 sh -c '! sudo ls -d "$1"/data/workspaces/*/https 2>/dev/null' sh "$HIRO_HOME"
  step "https on, with a new certificate" ok "" 120 through_core hiro https on
  check "https answers with the new one" 60 https serves
}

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

  https_checks

  group "Another account"
  check "refused: may not read the core's data" 300 other_account "may not read"

  group "Changes with the core stopped"
  step "stop the core" ok "" 120 core_stop || gate "the core didn't stop"
  # The stopped core's data is written by its own account (the design's "Work on the stopped core's data"): the
  # person's hiro, in the hiro group, only reads it
  step "people add, core stopped" ok "" 120 by_itself as_core people add LabStopped --role adult
  check "the person is there, core stopped" 60 people_has_as_core LabStopped
  step "people remove, core stopped" ok "" 120 by_itself as_core people remove LabStopped
  check "the person is gone, core stopped" 60 people_lacks_as_core LabStopped
  step "device revoke refused, core stopped" ok "" 120 refused_by_itself "Device not found" \
    as_core device revoke lab-no-such-device
  step "channel enable, core stopped" ok "" 120 by_itself as_core channel enable devices
  step "AI use set, core stopped" ok "" 120 by_itself set_use_as_core lab:three
  check "the three AI uses kept" 60 uses_kept lab:one lab:two lab:three
  step "start the core" ok "" 300 core_start || gate "the core didn't start again"
  check "the three AI uses kept after the start" 60 uses_kept lab:one lab:two lab:three
  check "the databases in WAL" 60 state wal

  group "A part that keeps stopping"
  check "devices killed six times: restarted, then down and the owner told" 300 devices_killed_six
  check "devices back after a restart of Hiro" 300 devices_back
}
