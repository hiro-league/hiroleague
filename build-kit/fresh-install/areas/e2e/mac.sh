#!/usr/bin/env bash
# The end-to-end area on the Mac (sourced by run-mac.sh, on steps.sh): the household the onboarding area just set up,
# walked in a headless browser as its owner walks it: the admin opens at the core's name, the owner signs in through
# its form, Providers shows the AI key, and the dashboard's Apps tile opens CodeHiro's page, signed in through
# HiroLeague's one sign-in. One part: no restart of the Mac.
#
# It runs right after the onboarding area, in the same run (machines.pick_areas holds them together), on its core:
# NAME, OWNER and LAB_PASSWORD are onboarding's. The browser is Playwright's (areas/e2e/requirements.txt) in a
# folder of its own, its Chromium from Playwright's own downloads (a Mac needs no other library). On an Intel Mac
# CodeHiro doesn't install (onboarding says why), so its step is skipped there.
[ "$PART" = path ] || return 0  # one part: nothing after a restart
E2E="$BUNDLE/areas/e2e"
E2E_HOME="$HOME/hiro-e2e"
E2E_STATE="$E2E_HOME/session.json"  # the browser's sign-in between steps, never in the results
export E2E E2E_HOME E2E_STATE

browser_install() {  # Playwright, in its own environment
  uv venv --allow-existing --python 3.12 "$E2E_HOME/venv" &&
    uv pip install --python "$E2E_HOME/venv" -r "$E2E/requirements.txt"
}

chromium_install() {  # the headless Chromium alone
  "$E2E_HOME/venv/bin/python" -m playwright install --only-shell chromium
}

walk() {  # one step of the walk (browser.py)
  "$E2E_HOME/venv/bin/python" "$E2E/browser.py" "$NAME" "$@"
}
export -f browser_install chromium_install walk
gate_first() { [ -n "$SKIP_WHY" ] || gate "$1"; }  # a skipped step keeps the reason the first gate gave

SINCE_E2E="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
if [ -z "${LAB_PASSWORD:-}" ] || [ -z "${NAME:-}" ]; then
  gate "it walks the household the onboarding area sets up, and that area didn't run before it"
fi

group "The browser"
step "Playwright (uv pip install)" ok "" 900 browser_install || gate_first "Playwright didn't install"
step "Chromium (playwright install)" ok "" 1800 chromium_install || gate_first "no headless browser on this machine"

group "The admin, in the browser"
check "the admin answers at $NAME.local" 120 admin_answers || gate_first "the admin doesn't answer"
step "the admin opens at $NAME.local" ok "the sign-in form shows" 120 walk opens
step "the owner signs in" ok "the dashboard shows" 120 walk sign-in "$OWNER" || gate_first "the owner couldn't sign in"
step "Providers shows the AI key (Scan environment)" ok "" 120 walk providers
GATED="$SKIP_WHY"  # steps.sh's gate: only the app's step is skipped when CodeHiro doesn't run
if [ -z "$GATED" ] && ! codehiro_runs >/dev/null 2>&1; then
  if [ "$INTEL" = yes ]; then
    gate "an Intel Mac: CodeHiro has no build for it (onboarding's CodeHiro steps)"
  else
    gate "CodeHiro doesn't run here: onboarding's CodeHiro steps say why"
  fi
fi
step "the Apps tile opens CodeHiro, signed in" ok "signed in" 300 walk app CodeHiro
gate "$GATED"

check "problems in the logs" 300 sh -c "hiro logs problems --since $SINCE_E2E --json | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo cat '$CORE_HOME/logs/hiro.log' | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' service"
