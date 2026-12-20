#!/usr/bin/env bash
# What the areas after install share on Linux and the Mac (sourced by an area's script, on steps.sh). Each of them
# starts from a machine with no core, whatever an earlier area of the run left there, so it tests its own whole path:
# a first install, or a release first.
#
# CORE_HOME is the Hiro home (the Mac's run script sets HOME_DIR; Linux's is /opt/hiroleague).
CORE_HOME="${HOME_DIR:-/opt/hiroleague}"
export CORE_HOME

# no_key_left <folder> [<folder in it to leave out>]: no private key in any file there (the programs and the pinned
# downloads hold libraries' own test keys)
no_key_left() {
  local found
  found="$(sudo grep -rIl --exclude-dir=cache --exclude-dir=releases --exclude-dir=python --exclude-dir=channels \
    --exclude-dir="${2:-cache}" -e "PRIVATE KEY-----" "$1" 2>/dev/null)"
  [ -z "$found" ] || { echo "a key left behind: $found"; return 1; }
  echo "no key left in $1"
}

# clear_core: the core an earlier area left, taken away by the core's own commands (its service, every workspace,
# the program), then what those keep on purpose (the Hiro home and the secrets file), so the next install is a first
# one. The pinned downloads in the Hiro home stay: the run put them there for every install. A machine with no core
# has nothing to clear.
clear_core() {
  local hiro
  # An earlier area's wrapper (use_next_sign_in) goes first: the person's own command is the one to clear
  rm -rf "$HOME/.lab-signed-in"
  hash -r
  hiro="$(command -v hiro)" || { echo "no core on this machine"; return 0; }
  echo "\$ sudo $hiro service uninstall"
  sudo "$hiro" service uninstall || return 1
  # The service's data is kept, with the certificate's key in its workspace (deleted below); the front door's folder
  # stays too, and it must keep no key
  no_key_left "$CORE_HOME" data || return 1
  echo "\$ hiro uninstall --purge --yes"
  "$hiro" uninstall --purge --yes || return 1
  echo "\$ uv tool uninstall hiroleague"
  uv tool uninstall hiroleague || return 1
  sudo find "$CORE_HOME" -mindepth 1 -maxdepth 1 ! -name cache -exec rm -rf {} + 2>/dev/null
  sudo rm -rf /etc/hiro  # Linux's secrets file (the Mac's is in the Hiro home)
  no_key_left "$CORE_HOME" || return 1
  ls -la "$CORE_HOME" 2>/dev/null
  if command -v hiro; then echo "hiro is still on the PATH"; return 1; fi
  echo "the core is gone"
}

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

# a_python: a Python 3.12 for the area's helpers (Linux's own; on the Mac /usr/bin/python3 asks to install Xcode's
# tools, so uv's)
a_python() {
  if [ "$(uname -s)" = Darwin ]; then uv run --no-project --python 3.12 python "$@"; else python3 "$@"; fi
}

# a_password: a new password for a throwaway account, never kept
a_password() {
  printf 'lab-%s' "$(od -An -N9 -tx1 /dev/urandom | tr -d ' \n')"
}
export -f clear_core no_key_left signed_in use_next_sign_in a_python
