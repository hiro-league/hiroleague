#!/usr/bin/env bash
# Deploy HiroLeague on a Linux server where it runs as a systemd service (`hiro service install`).
# Normally run by the post-receive hook after `git push <server> main`; can be run by hand from the
# checkout (~/hiroleague/deploy/deploy.sh) to redeploy the same commit.
#
# Follows the deploy standard (hiro-docs standards/workflow/deploy.md):
#   1. checks first: ./scripts/check.sh; a failure stops here with nothing changed;
#   2. installs the core's packages for this commit with uv into a new release folder
#      $HIRO_HOME/releases/<time>-<version>-<commit>, never this checkout: the PC builds them (`hiro-work deploy`,
#      build-kit/package.py --core: the admin pages inside, every wheel stamped with the release) and hands them to
#      ~/.cache/hiro-deploy/hiroleague/<commit> before its push; they move into the release's packages/ folder, where
#      the core finds its channels' wheels. The service runs $HIRO_HOME/current/bin/hiro, a link;
#      then installs the WhatsApp plugin's own uv tool again from the same packages, when it is installed;
#   3. stops the service, copies the workspace databases (hiro-db-snapshot, as root: SQLite through
#      its backup, the Kuzu graph as files, which only works while the server is stopped), then tries the
#      new release's database steps on another copy (hiro-db-snapshot trial: `python -m hirocli.predeploy`, as
#      the service's user, on the release `$HIRO_HOME/next` links to); a step that fails or loses rows starts
#      the current version again with nothing changed (safety.md, "A migration is tried on a copy first");
#   4. points `current` at the new release, starts the service, polls its /status;
#   5. if it doesn't answer: puts the copied databases back, points `current` at the previous
#      release and starts that again.
#
# Settings (environment variables, defaults in brackets):
#   HIRO_HOME           [/opt/hiroleague] where releases are installed; readable by the service's user
#   HIRO_SERVICE        [hiro] the systemd service (hiro.service)
#   HIRO_HEALTH_URL     [http://127.0.0.1:18080/status] the server's /status (first workspace's port)
#   HIRO_HEALTH_TOKEN   [~/.local/share/hiro/workspaces/default/run/control.token] that workspace's control token,
#                       new at each start: /status answers only a call that carries it
#   HIRO_HEALTH_TIMEOUT [240] seconds to wait for it after a start
#   HIRO_PYTHON         [3.12] Python version uv installs into
#   HIRO_TORCH_BACKEND  [cpu] torch's build (uv's --torch-backend): cpu, or a GPU one (auto, cu130...)
#   HIRO_KEEP_RELEASES  [3] releases kept on disk (the current one included)
#
# Run by hand (~/hiroleague/deploy/deploy.sh), it needs this commit's packages handed over again: deploy from the PC.
#
# Needs: uv, node + npm, curl; the sudoers line and the root helper from the deploy guide
#   (hiro-docs mintdocs/build/local-build/server-deploy.mdx).
set -euo pipefail
# Fix: the push hook runs this with the login's umask (002 on Ubuntu), which left the releases, their Python and the
# channels writable by the deploy user's group, so an account in that group could change the core's code (Simone,
# Dec 5, 2026). What the deploy makes is writable by the deploy user alone, and readable by all.
umask 022

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HIRO_HOME="${HIRO_HOME:-/opt/hiroleague}"
HIRO_SERVICE="${HIRO_SERVICE:-hiro}"
HIRO_HEALTH_URL="${HIRO_HEALTH_URL:-http://127.0.0.1:18080/status}"
HIRO_HEALTH_TOKEN="${HIRO_HEALTH_TOKEN:-${HOME}/.local/share/hiro/workspaces/default/run/control.token}"
HIRO_HEALTH_TIMEOUT="${HIRO_HEALTH_TIMEOUT:-240}"
HIRO_PYTHON="${HIRO_PYTHON:-3.12}"
HIRO_TORCH_BACKEND="${HIRO_TORCH_BACKEND:-cpu}"
HIRO_KEEP_RELEASES="${HIRO_KEEP_RELEASES:-3}"

UNIT="${HIRO_SERVICE}.service"
SYSTEMCTL=/usr/bin/systemctl
SNAPSHOT_HELPER=/usr/local/sbin/hiro-db-snapshot
CURRENT="${HIRO_HOME}/current"

say() { echo "hiroleague: $*"; }
die() { say "$*"; exit 1; }

# --- 0. What this needs -----------------------------------------------------------------------
for cmd in uv npm curl git; do
  command -v "$cmd" >/dev/null 2>&1 || die "'$cmd' is not installed or not on PATH; see the deploy guide (hiro-docs mintdocs/build/local-build/server-deploy.mdx, Server prerequisites)."
done
[ -d "$HIRO_HOME" ] && [ -w "$HIRO_HOME" ] \
  || die "$HIRO_HOME is missing or not writable by $(id -un); see the deploy guide (hiro-docs mintdocs/build/local-build/server-deploy.mdx, First-time setup)."

cd "$REPO_ROOT"
# The checks compare generated files with `git diff`, so the checkout must be a git repo: the post-receive
# hook makes it one (it fetches the pushed main from ~/hiroleague.git). Never point GIT_DIR at the bare repo
# here: everything the checks run inherits it, tests included.
[ -d "$REPO_ROOT/.git" ] \
  || die "$REPO_ROOT is not a git repo: push to the server again (its post-receive hook makes it one); see the deploy guide (hiro-docs mintdocs/build/local-build/server-deploy.mdx)."
COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
# The core's packages the PC built for this commit (hiro-work deploy hands them over before its push)
HANDED="${HOME}/.cache/hiro-deploy/hiroleague/$(git rev-parse HEAD 2>/dev/null || echo unknown)"
[ -r "${HANDED}/VERSION" ] \
  || die "the core's packages for ${COMMIT} weren't handed over (${HANDED}): deploy from the PC (hiro-work deploy), which builds them. Nothing was changed."
VERSION="$(tr -d '[:space:]' < "${HANDED}/VERSION")"
# The release folder says its version, and its commit last (hiro-work deploy reads the commit from the link's end)
RELEASE_ID="$(date -u +%Y%m%dT%H%M%SZ)-${VERSION}-${COMMIT}"
RELEASE_DIR="${HIRO_HOME}/releases/${RELEASE_ID}"
say "deploying ${COMMIT} as release ${RELEASE_ID}"

# --- 1. Checks (stop on failure, nothing changed) ---------------------------------------------
# check.sh installs nothing: the dev setup does, and here the deploy is the dev setup.
# `npm ci` installs exactly package-lock.json (as the PyPI release build does).
say "installing the admin UI's packages (npm ci)"
(cd admin_frontend && npm ci --no-audit --no-fund) || die "npm ci failed: nothing was changed."
# The shared UI kit (ui-kit/) has packages of its own: check.sh's "ui-kit: check" part needs them (the admin UI's
# build only copies the kit's source, ui-kit/scripts/kit-sync.mjs). Without this the first deploy with the kit fails its check.
say "installing the UI kit's packages (npm ci)"
(cd ui-kit && npm ci --no-audit --no-fund) || die "npm ci (ui-kit) failed: nothing was changed."
say "running the checks (scripts/check.sh)"
./scripts/check.sh || die "checks failed: nothing was changed."

# --- 2. Install the new release from its packages (the running service is untouched) ----------
NEXT="${HIRO_HOME}/next"  # the release the trial runs (3): set before the stop, gone once it is current or dropped
cleanup_release() { rm -f "$NEXT"; rm -rf "$RELEASE_DIR"; }

say "installing ${VERSION} into ${RELEASE_DIR}"
mkdir -p "${RELEASE_DIR}"
# The packages stay with the release: the core installs its channels from them (services/channel_install.py)
PACKAGES="${RELEASE_DIR}/packages"
mv "$HANDED" "$PACKAGES" || { cleanup_release; die "could not move the handed packages into the release: nothing was changed."; }
# (A channel's own tool takes hiro-release.txt alone: the core's packages at the release, its other versions its own.)
# Every wheel is named by its release (0.3.14+b87, or a dev build that names its commit), so uv's cache never hands
# back other code under the same name, and the constraints pin uv.lock's versions (the ones the PC's check tested)
# and the core's own packages at this release.
CONSTRAINTS="${PACKAGES}/hiro-constraints.txt"
CORE_WHEEL="$(ls "${PACKAGES}"/hiroleague-"${VERSION}"-*.whl 2>/dev/null | head -n 1)"
[ -n "$CORE_WHEEL" ] || { cleanup_release; die "the handed packages have no hiroleague wheel of ${VERSION}: nothing was changed."; }
# Each release gets its own tool and command folders, so the previous one stays installed and
# going back is moving a link. Python goes in a folder under HIRO_HOME too: anything uv puts in
# the deploy user's home would not be readable by a dedicated service user. torch is the processor-only build unless
# HIRO_TORCH_BACKEND names a GPU one: PyPI's Linux torch brings NVIDIA's ~2 GB, which the local reranker doesn't need.
if ! UV_TOOL_DIR="${RELEASE_DIR}/tools" UV_TOOL_BIN_DIR="${RELEASE_DIR}/bin" \
     UV_PYTHON_INSTALL_DIR="${HIRO_HOME}/python" \
     uv tool install --python "$HIRO_PYTHON" --torch-backend "$HIRO_TORCH_BACKEND" --constraints "$CONSTRAINTS" \
       --find-links "$PACKAGES" "$CORE_WHEEL"; then
  cleanup_release; die "install failed: nothing was changed."
fi
"${RELEASE_DIR}/bin/hiro" --help >/dev/null 2>&1 \
  || { cleanup_release; die "the new release's 'hiro' does not run: nothing was changed."; }
chmod -R a+rX "$RELEASE_DIR" "${HIRO_HOME}/python" 2>/dev/null || true

# --- 2b. The WhatsApp plugin's own tool (the running service is still untouched) --------------
# The WhatsApp plugin runs from a uv tool of its own, outside the release (neonize needs packages the core's
# environment can't hold). It is part of the core's release (one number), so every deploy installs it again from the
# release's own wheel and proves it starts: a package the SDK or the commons gains would otherwise stop the plugin at
# import while the core stays healthy (2026-11-20: opentelemetry; WhatsApp was down for three days, unnoticed). Only a
# tool that is installed (in the home, or still editable from this checkout); skipped where there is none.
# The tool lives in the Hiro home's channels, where the core installs, upgrades and removes a channel
# (services/channel_install.py). One still in this account's own uv tools moves there once (Michel, Nov 28, 2026):
# installed in the home here, its row pointed at it while the service is stopped (3, after the databases are
# copied, so going back puts the old row back), the old tool removed once the new release answers (4).
WA_SRC="${REPO_ROOT}/hiroserver/channels/hiro-channel-whatsapp"
CHANNELS="${HIRO_HOME}/channels"
WA_BIN="${CHANNELS}/bin/hiro-channel-whatsapp"
WA_OLD_BIN="$(uv tool dir --bin 2>/dev/null || true)/hiro-channel-whatsapp"
from_checkout() { [ -f "$1" ] && grep -qF "editable = \"${WA_SRC}\"" "$1"; }
WA_MOVE=""
from_checkout "$(uv tool dir 2>/dev/null || true)/hiro-channel-whatsapp/uv-receipt.toml" && WA_MOVE=yes
# The core finds uv in the Hiro home: the service's PATH holds the release's bin, not this account's uv
mkdir -p "${HIRO_HOME}/bin" "$CHANNELS"
install -m 0755 "$(command -v uv)" "${HIRO_HOME}/bin/uv"
WA_WHEEL="$(ls "${PACKAGES}"/hiro_channel_whatsapp-"${VERSION}"-*.whl 2>/dev/null | head -n 1)"
if [ -n "$WA_MOVE" ] || [ -f "${CHANNELS}/tools/hiro-channel-whatsapp/uv-receipt.toml" ]; then
  [ -n "$WA_WHEEL" ] || { cleanup_release; die "the handed packages have no WhatsApp wheel of ${VERSION}: the core is untouched (the running release goes on)."; }
  say "installing the WhatsApp plugin's tool again in ${CHANNELS}, from ${VERSION}'s wheel"
  if ! UV_TOOL_DIR="${CHANNELS}/tools" UV_TOOL_BIN_DIR="${CHANNELS}/bin" UV_PYTHON_INSTALL_DIR="${HIRO_HOME}/python" \
       uv tool install --python "$HIRO_PYTHON" --reinstall --constraints "${PACKAGES}/hiro-release.txt" \
         --find-links "$PACKAGES" "$WA_WHEEL"; then
    cleanup_release
    die "the WhatsApp plugin's tool could not be installed: the core is untouched (the running release goes on). The tool may be half installed in ${CHANNELS}: deploy again."
  fi
  if ! "$WA_BIN" --help >/dev/null 2>&1; then
    cleanup_release
    die "the WhatsApp plugin does not start after its install ('${WA_BIN} --help' fails): the core is untouched (the running release goes on). Run that command to see why, then deploy again."
  fi
else
  say "the WhatsApp plugin's tool isn't installed: nothing to install again"
fi

switch_current() {  # $1 = release folder; atomic: a new link renamed over the old one
  ln -sfn "$1" "${CURRENT}.new"
  mv -Tf "${CURRENT}.new" "$CURRENT"
}

# The core's code, writable by the deploy user alone: the releases, their Python, uv and the channels, as earlier
# deploys left them too (made under the login's group-writable umask). Only what this user owns: a dedicated service
# user's own files in the channels (its uv cache) stay its own.
if ! find "${HIRO_HOME}/releases" "${HIRO_HOME}/python" "${HIRO_HOME}/bin" "$CHANNELS" -user "$(id -u)"      -perm /022 ! -type l -exec chmod go-w {} +; then
  say "warning: some of the core's code in ${HIRO_HOME} may still be writable by others (see find's words above)"
fi

# --- First deploy: no service yet -------------------------------------------------------------
if ! "$SYSTEMCTL" cat "$UNIT" >/dev/null 2>&1; then
  switch_current "$RELEASE_DIR"
  say "installed ${RELEASE_ID}. The service is not installed yet; install it once (as root):"
  say "  sudo ${CURRENT}/bin/hiro service install --user <user it runs as>"
  say "then finish the steps in the deploy guide (hiro-docs mintdocs/build/local-build/server-deploy.mdx, First-time setup)."
  exit 0
fi

# --- Before touching the service: everything the deploy relies on is in place ---------------
EXEC_START="$("$SYSTEMCTL" show -p ExecStart --value "$UNIT" 2>/dev/null || true)"
case "$EXEC_START" in
  *"${CURRENT}/bin/hiro "*) ;;
  *) cleanup_release
     die "${UNIT} does not run ${CURRENT}/bin/hiro, so a deploy would not change what runs. Reinstall it: sudo ${CURRENT}/bin/hiro service install --user <user>" ;;
esac
if ! cmp -s "${REPO_ROOT}/deploy/hiro-db-snapshot" "$SNAPSHOT_HELPER"; then
  cleanup_release
  die "${SNAPSHOT_HELPER} is missing or differs from deploy/hiro-db-snapshot; install it (as root): sudo install -o root -g root -m 0755 ${REPO_ROOT}/deploy/hiro-db-snapshot ${SNAPSHOT_HELPER}"
fi
PREVIOUS="$(readlink "$CURRENT" 2>/dev/null || true)"

HEALTH_LOCKED=""  # why the deploy can't read the answer of a release that answers (set by healthy)
healthy() {  # polls /status until the timeout: 0 once it answers "running": true; 2 when its last answers refused
             # this deploy's control token (HEALTH_LOCKED says why); 1 when nothing answered as running
  local deadline=$((SECONDS + HIRO_HEALTH_TIMEOUT))
  local token out code body
  HEALTH_LOCKED=""
  while [ "$SECONDS" -lt "$deadline" ]; do
    # The control token is read at each try (the new start writes its own) and handed to curl on its standard
    # input, never as an argument (safety.md: no secret in a command's arguments on Simone).
    token=""
    if [ -r "$HIRO_HEALTH_TOKEN" ]; then
      token="$(cat "$HIRO_HEALTH_TOKEN" 2>/dev/null || true)"
    fi
    # Body and HTTP code read whole first (with pipefail, `curl | grep -q` can fail on curl's broken pipe); the code
    # is the last line. A fix: with -f every refusal read as no answer, so a release that answered 401 to a token
    # this deploy couldn't read was rolled back as broken. Now only no answer at all leads to going back.
    out="$(printf 'header = "Authorization: Bearer %s"\n' "$token" \
           | curl -sS --max-time 5 -w '\n%{http_code}' -K - "$HIRO_HEALTH_URL" 2>/dev/null || true)"
    code="${out##*$'\n'}"
    body="${out%$'\n'*}"
    if [ "$code" = "200" ] && [[ "$body" =~ \"running\":\ *true ]]; then
      HEALTH_LOCKED=""
      return 0
    fi
    # A refusal is polled on (a fix: the first 401 gave up, though a start answers it until it writes its new
    # token); only the last answers being refusals makes it the token's case at the end.
    if [ "$code" = "401" ] || [ "$code" = "403" ]; then
      if [ ! -e "$HIRO_HEALTH_TOKEN" ]; then
        HEALTH_LOCKED="${HIRO_HEALTH_TOKEN} isn't there, and the port answers ${code}"
      elif [ ! -r "$HIRO_HEALTH_TOKEN" ]; then
        HEALTH_LOCKED="$(id -un) may not read ${HIRO_HEALTH_TOKEN}, and the port answers ${code}"
      else
        HEALTH_LOCKED="the port refuses the token in ${HIRO_HEALTH_TOKEN} with ${code}"
      fi
    else
      HEALTH_LOCKED=""
    fi
    sleep 3
  done
  [ -n "$HEALTH_LOCKED" ] && return 2
  return 1
}

say_locked() {  # $1: the release that answers. Said plainly: nothing is broken, and nothing goes back
  say "$1 answers ${HIRO_HEALTH_URL}, but this deploy can't read its control token (${HEALTH_LOCKED})."
  say "it is left running as it is: nothing went back. Check it by hand, then give this deploy's user read access" \
      "to the token (HIRO_HEALTH_TOKEN names the workspace's run/control.token)."
}

show_logs() {  # the journal is readable by members of the adm / systemd-journal groups
  journalctl -u "$UNIT" -n 40 --no-pager 2>/dev/null || say "(can't read the journal: add $(id -un) to the adm group to see it here)"
}

# --- 3. Stop, copy the databases --------------------------------------------------------------
say "stopping ${UNIT}"
sudo -n "$SYSTEMCTL" stop "$UNIT" \
  || { cleanup_release; die "could not stop ${UNIT} (is the sudoers line from the deploy guide in place?): nothing was changed."; }
say "copying the databases"
if ! sudo -n "$SNAPSHOT_HELPER" save "$UNIT"; then
  say "database copy failed: starting the current version again"
  sudo -n "$SYSTEMCTL" start "$UNIT" || true
  cleanup_release
  die "deploy stopped before any change (the databases were not copied)."
fi
ln -sfn "$RELEASE_DIR" "${NEXT}.new" && mv -Tf "${NEXT}.new" "$NEXT"
say "trying ${VERSION}'s database steps on a copy of the databases"
if ! sudo -n "$SNAPSHOT_HELPER" trial "$UNIT"; then
  say "${VERSION}'s database steps are not safe on a copy (above): starting the current version again"
  sudo -n "$SYSTEMCTL" start "$UNIT" || true
  cleanup_release
  die "deploy stopped before any change: the live databases were not touched. (sudo saying a password is required means the sudoers line lacks '${SNAPSHOT_HELPER} trial ${UNIT}': the deploy guide, hiro-docs mintdocs/build/local-build/server-deploy.mdx, Sudoers line.)"
fi
if [ -n "$WA_MOVE" ]; then  # the one move (2b): every workspace's WhatsApp row starts the home's program
  say "pointing WhatsApp at its program in ${CHANNELS}"
  if ! "${RELEASE_DIR}/tools/hiroleague/bin/python" -c 'import sys
from hirocli.services.channel_install import move_program
print("moved in:", ", ".join(move_program("whatsapp", sys.argv[1], sys.argv[2])) or "no workspace")' \
       "$WA_OLD_BIN" "$WA_BIN"; then
    say "could not point WhatsApp at ${WA_BIN}: it keeps its old program, which stays"
    WA_MOVE=""
  fi
fi

# --- 4. Switch and start ----------------------------------------------------------------------
switch_current "$RELEASE_DIR"
rm -f "$NEXT"
say "starting ${RELEASE_ID}"
sudo -n "$SYSTEMCTL" start "$UNIT" || say "start failed"
health=0
healthy || health=$?
if [ "$health" -eq 2 ]; then
  say_locked "$RELEASE_ID"
  exit 1
fi
if [ "$health" -eq 0 ]; then
  # Keep the newest HIRO_KEEP_RELEASES releases (names sort by time); never the current one.
  current_target="$(readlink "$CURRENT")"
  # A release someone ran with sudo (`sudo .../bin/hiro service install`) holds root-owned
  # __pycache__ files the deploy user can't delete. Not removing an old release must not fail a
  # deploy that already answers (set -e ended the script here on 2026-11-06): say how to remove it.
  find "${HIRO_HOME}/releases" -mindepth 1 -maxdepth 1 -type d | sort -r \
    | tail -n +"$((HIRO_KEEP_RELEASES + 1))" | while read -r old; do
        [ "$old" = "$current_target" ] || rm -rf "$old" 2>/dev/null \
          || say "could not remove the old release $(basename "$old") (files owned by another user, e.g. root from a sudo run); remove it with: sudo rm -rf $old"
      done
  if [ -n "$WA_MOVE" ]; then  # the move is done: the old tool goes (going back would still have found it)
    if uv tool uninstall hiro-channel-whatsapp >/dev/null 2>&1; then
      say "removed the WhatsApp plugin's old tool from $(id -un)'s own uv tools"
    else
      say "could not remove the WhatsApp plugin's old tool; remove it with: uv tool uninstall hiro-channel-whatsapp"
    fi
  fi
  say "deployed ${RELEASE_ID}: ${HIRO_HEALTH_URL} answers."
  exit 0
fi

# --- 5. Go back -------------------------------------------------------------------------------
say "${RELEASE_ID} did not answer ${HIRO_HEALTH_URL} within ${HIRO_HEALTH_TIMEOUT} s. Its last log lines:"
show_logs
say "going back: stopping it, putting the copied databases back"
sudo -n "$SYSTEMCTL" stop "$UNIT" || say "stop failed"
if ! sudo -n "$SNAPSHOT_HELPER" restore "$UNIT"; then
  die "ROLLBACK INCOMPLETE: the databases could not be put back. The service is stopped; the copy is in /var/backups/hiro/${UNIT}."
fi
if [ -z "$PREVIOUS" ] || [ ! -d "$PREVIOUS" ]; then
  die "ROLLBACK INCOMPLETE: no previous release to go back to. Databases restored; the service is stopped."
fi
switch_current "$PREVIOUS"
say "starting the previous release ($(basename "$PREVIOUS"))"
sudo -n "$SYSTEMCTL" start "$UNIT" || say "start failed"
health=0
healthy || health=$?
if [ "$health" -eq 0 ]; then
  say "rolled back to $(basename "$PREVIOUS"); it answers. The failed release stays in ${RELEASE_DIR} for a look."
elif [ "$health" -eq 2 ]; then
  say_locked "the previous release ($(basename "$PREVIOUS"))"
else
  say "ROLLBACK INCOMPLETE: the previous release does not answer either. Its last log lines:"
  show_logs
fi
exit 1
