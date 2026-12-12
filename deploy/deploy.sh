#!/usr/bin/env bash
# Deploy HiroLeague on a Linux server where it runs as a systemd service (`hiro service install`).
# Normally run by the post-receive hook after `git push <server> main`; can be run by hand from the
# checkout (~/hiroleague/deploy/deploy.sh) to redeploy the same commit.
#
# Follows the deploy standard (hiro-docs standards/workflow/deploy.md):
#   1. checks first: ./scripts/check.sh; a failure stops here with nothing changed;
#   2. installs the core's packages for this commit into a new release folder
#      $HIRO_HOME/releases/<time>-<version>-<commit>, never this checkout: the PC builds them (`hiro-work deploy`,
#      build-kit/package.py --core: the admin pages inside, every wheel stamped with the release) and hands them to
#      ~/.cache/hiro-deploy/hiroleague/<commit> before its push. The release is root's (the design's phase 13: the core's
#      account can't change what root's administrator step runs), so the release helper puts it in place
#      (/usr/local/sbin/hiro-release, through the installer's passwordless sudo line): it copies them into the
#      release's packages/ folder, where the core finds its channels' wheels, installs them with uv, proves the release
#      starts as the core's account, and installs the WhatsApp plugin's own uv tool again from the same packages, when
#      it is installed. The service runs $HIRO_HOME/current/bin/hiro, a link;
#   3. stops the service, copies the workspace databases (hiro-db-snapshot, as root: SQLite through
#      its backup, the Kuzu graph as files, which only works while the server is stopped), then tries the
#      new release's database steps on another copy (hiro-db-snapshot trial: `python -m hirocli.predeploy`, as
#      the service's user, on the release `$HIRO_HOME/next` links to); a step that fails or loses rows starts
#      the current version again with nothing changed (safety.md, "A migration is tried on a copy first");
#   4. points `current` at the new release (the helper), starts the service, polls its /status;
#   5. if it doesn't answer: puts the copied databases back, points `current` at the previous
#      release and starts that again.
#
# Settings (environment variables, defaults in brackets):
#   HIRO_HOME           [/opt/hiroleague] where releases are installed (the unit's own, the helpers find it there)
#   HIRO_SERVICE        [hiro] the systemd service (hiro.service)
#   HIRO_HEALTH_URL     [http://127.0.0.1:18080/status] the server's /status (first workspace's port)
#   HIRO_HEALTH_TOKEN   [<the unit's HIRO_DATA_DIR>/workspaces/default/run/control.token] that workspace's control
#                       token, new at each start: /status answers only a call that carries it; this account reads it
#                       through the core's group (hiro)
#   HIRO_HEALTH_TIMEOUT [240] seconds to wait for it after a start
#   HIRO_PYTHON         [3.12] Python version uv installs into
#   HIRO_TORCH_BACKEND  [cpu] torch's build (uv's --torch-backend): cpu, or a GPU one (auto, cu130...)
#   HIRO_KEEP_RELEASES  [3] releases kept on disk (the current one included)
#
# Run by hand (~/hiroleague/deploy/deploy.sh), it needs this commit's packages handed over again: deploy from the PC.
#
# Needs: node + npm, curl; the service installed (`sudo hiro service install`, which writes the passwordless lines in
#   /etc/sudoers.d/hiro) and the two root helpers from the deploy guide (hiro-docs
#   mintdocs/build/local-build/server-deploy.mdx).
set -euo pipefail
# Fix: the push hook runs this with the login's umask (002 on Ubuntu), which left the releases, their Python and the
# channels writable by the deploy user's group, so an account in that group could change the core's code (Simone,
# Dec 5, 2026). What the deploy makes is writable by the deploy user alone, and readable by all.
umask 022

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HIRO_HOME="${HIRO_HOME:-/opt/hiroleague}"
HIRO_SERVICE="${HIRO_SERVICE:-hiro}"
HIRO_HEALTH_URL="${HIRO_HEALTH_URL:-http://127.0.0.1:18080/status}"
HIRO_HEALTH_TIMEOUT="${HIRO_HEALTH_TIMEOUT:-240}"
HIRO_PYTHON="${HIRO_PYTHON:-3.12}"
HIRO_TORCH_BACKEND="${HIRO_TORCH_BACKEND:-cpu}"
HIRO_KEEP_RELEASES="${HIRO_KEEP_RELEASES:-3}"

UNIT="${HIRO_SERVICE}.service"
SYSTEMCTL=/usr/bin/systemctl
SNAPSHOT_HELPER=/usr/local/sbin/hiro-db-snapshot
RELEASE_HELPER=/usr/local/sbin/hiro-release
CURRENT="${HIRO_HOME}/current"
# The core's data folder, as its unit names it (HIRO_DATA_DIR); a unit that names none (a core still under this
# person's account, before `sudo hiro service install` moves it) keeps it in this account's own folder
DATA_DIR="$("$SYSTEMCTL" show -p Environment --value "$UNIT" 2>/dev/null | tr ' ' '\n' | sed -n 's/^HIRO_DATA_DIR=//p' | head -n 1)"
DATA_DIR="${DATA_DIR:-${HOME}/.local/share/hiro}"
HIRO_HEALTH_TOKEN="${HIRO_HEALTH_TOKEN:-${DATA_DIR}/workspaces/default/run/control.token}"
# Who writes the Hiro home's program: its owner. A home whose releases are this account's (a core still under this
# person's account) is written by it, with the same helper; a root's home through the helper's passwordless line.
AS_HOME=(sudo -n)
[ -O "${HIRO_HOME}/releases" ] && AS_HOME=()
release() {  # release <verb> <argument>...: the release helper, as the Hiro home's owner
  "${AS_HOME[@]}" "$RELEASE_HELPER" "$1" "$UNIT" "${@:2}"
}

say() { echo "hiroleague: $*"; }
die() { say "$*"; exit 1; }

# --- 0. What this needs -----------------------------------------------------------------------
for cmd in npm curl git; do
  command -v "$cmd" >/dev/null 2>&1 || die "'$cmd' is not installed or not on PATH; see the deploy guide (hiro-docs mintdocs/build/local-build/server-deploy.mdx, Server prerequisites)."
done
# --- First deploy: no service yet ---------------------------------------------------------------
# The service install makes the Hiro home, its account and the lines the deploy runs through: it comes first.
"$SYSTEMCTL" cat "$UNIT" >/dev/null 2>&1 \
  || die "${UNIT} isn't installed: install the service first (the deploy guide, hiro-docs mintdocs/build/local-build/server-deploy.mdx, First-time setup). Nothing was changed."
for helper in hiro-db-snapshot hiro-release; do
  cmp -s "${REPO_ROOT}/deploy/${helper}" "/usr/local/sbin/${helper}" \
    || die "/usr/local/sbin/${helper} is missing or differs from deploy/${helper}; install it (as root): sudo install -o root -g root -m 0755 ${REPO_ROOT}/deploy/${helper} /usr/local/sbin/${helper}"
done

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
cleanup_release() { release drop "$RELEASE_ID" >/dev/null 2>&1 || true; }
# The packages stay with the release (the helper copies them into its packages/ folder): the core installs its
# channels from them (services/channel_install.py). Every wheel is named by its release (0.3.14+b87, or a dev build
# that names its commit), so uv's cache never hands back other code under the same name, and the constraints pin
# uv.lock's versions (the ones the PC's check tested). torch is the processor-only build unless HIRO_TORCH_BACKEND
# names a GPU one: PyPI's Linux torch brings NVIDIA's ~2 GB, which the local reranker doesn't need. The WhatsApp
# plugin's own tool is installed again from the same packages and must start (a package the SDK or the commons gains
# would otherwise stop it at import while the core stays healthy: 2026-11-20, WhatsApp down for three days).
say "installing ${VERSION} into ${RELEASE_DIR}"
if ! release install "$HANDED" "$RELEASE_ID" "$HIRO_PYTHON" "$HIRO_TORCH_BACKEND"; then
  cleanup_release
  die "the release could not be put in place (above; sudo saying a password is required means /etc/sudoers.d/hiro lacks the helper's line: install the service again). The core is untouched (the running release goes on)."
fi
rm -rf "$HANDED"

# --- Before touching the service: everything the deploy relies on is in place ---------------
EXEC_START="$("$SYSTEMCTL" show -p ExecStart --value "$UNIT" 2>/dev/null || true)"
case "$EXEC_START" in
  *"${CURRENT}/bin/hiro "*) ;;
  *) cleanup_release
     die "${UNIT} does not run ${CURRENT}/bin/hiro, so a deploy would not change what runs. Reinstall it: sudo ${CURRENT}/bin/hiro service install" ;;
esac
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
# The stop is the core's signal (Ground B, phase 12): it refuses new long work, lets Hiro's answers and the apps' asks
# running now finish, then stops; what still runs 35 s on is cut, within the unit's TimeoutStopSec.
say "stopping ${UNIT} (what runs now may finish first, 35 s at most)"
sudo -n "$SYSTEMCTL" stop "$UNIT" \
  || { cleanup_release; die "could not stop ${UNIT} (is the sudoers line from the deploy guide in place?): nothing was changed."; }
say "copying the databases"
if ! sudo -n "$SNAPSHOT_HELPER" save "$UNIT"; then
  say "database copy failed: starting the current version again"
  sudo -n "$SYSTEMCTL" start "$UNIT" || true
  cleanup_release
  die "deploy stopped before any change (the databases were not copied)."
fi
release next "$RELEASE_ID" >/dev/null || { sudo -n "$SYSTEMCTL" start "$UNIT" || true; cleanup_release; die "could not point next at the new release: nothing was changed."; }
say "trying ${VERSION}'s database steps on a copy of the databases"
if ! sudo -n "$SNAPSHOT_HELPER" trial "$UNIT"; then
  say "${VERSION}'s database steps are not safe on a copy (above): starting the current version again"
  sudo -n "$SYSTEMCTL" start "$UNIT" || true
  cleanup_release
  die "deploy stopped before any change: the live databases were not touched. (sudo saying a password is required means the sudoers line lacks '${SNAPSHOT_HELPER} trial ${UNIT}': the deploy guide, hiro-docs mintdocs/build/local-build/server-deploy.mdx, Sudoers line.)"
fi
# --- 4. Switch and start ----------------------------------------------------------------------
release switch "$RELEASE_ID" >/dev/null || { sudo -n "$SYSTEMCTL" start "$UNIT" || true; cleanup_release; die "could not point current at the new release: the current version starts again, nothing was changed."; }
say "starting ${RELEASE_ID}"
sudo -n "$SYSTEMCTL" start "$UNIT" || say "start failed"
health=0
healthy || health=$?
if [ "$health" -eq 2 ]; then
  say_locked "$RELEASE_ID"
  exit 1
fi
if [ "$health" -eq 0 ]; then
  # Keep the newest HIRO_KEEP_RELEASES releases (names sort by time); never the current one. Not removing an old
  # release must not fail a deploy that already answers (set -e ended the script here on 2026-11-06).
  release prune "$HIRO_KEEP_RELEASES" || say "could not remove the old releases (above); the next deploy tries again"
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
release switch "$(basename "$PREVIOUS")" >/dev/null \
  || die "ROLLBACK INCOMPLETE: current could not be pointed at $(basename "$PREVIOUS"). Databases restored; the service is stopped."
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
