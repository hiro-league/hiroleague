#!/usr/bin/env bash
# The end-to-end area on a Linux machine (sourced by run-linux.sh, on steps.sh): the household the onboarding area
# just set up, walked in a headless browser as its owner walks it: the admin opens at the core's name, the owner signs
# in through its form, Providers shows the AI key, and the dashboard's Apps tile opens CodeHiro's page, signed in
# through HiroLeague's one sign-in.
#
# It runs right after the onboarding area, in the same run (machines.pick_areas holds them together), on its core:
# NAME, OWNER and LAB_PASSWORD are onboarding's. The browser is Playwright's (areas/e2e/requirements.txt) in a
# folder of its own, its Chromium from Playwright's own downloads, with the system libraries it needs (apt).
E2E="$BUNDLE/areas/e2e"
E2E_HOME="$HOME/hiro-e2e"
E2E_STATE="$E2E_HOME/session.json"  # the browser's sign-in between steps, never in the results
export E2E E2E_HOME E2E_STATE

browser_install() {  # Playwright, in its own environment
  uv venv --allow-existing --python 3.12 "$E2E_HOME/venv" &&
    uv pip install --python "$E2E_HOME/venv" -r "$E2E/requirements.txt"
}

chromium_install() {  # the headless Chromium alone, and the libraries it needs (Playwright asks apt, through sudo)
  # Playwright's own Node needs libatomic before it can install anything, and Ubuntu's minimal image lacks it
  sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends libatomic1 &&
    "$E2E_HOME/venv/bin/python" -m playwright install --with-deps --only-shell chromium
}

walk() {  # one step of the walk (browser.py)
  "$E2E_HOME/venv/bin/python" "$E2E/browser.py" "$NAME" "$@"
}
walk_https() {  # the same at https, with a session of its own (the cookie is https's)
  E2E_ADMIN="https://$NAME.local" E2E_STATE="$E2E_HOME/session-https.json" walk "$@"
}

hiro_certificate() { a_python "$BUNDLE/areas/install/https.py" "$NAME" file "$E2E_HOME/hiro.crt"; }

trust_hiro() {
  # Chromium on Linux reads the person's own NSS store
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends libnss3-tools || return 1
  hiro_certificate && mkdir -p "$HOME/.pki/nssdb" || return 1
  [ -f "$HOME/.pki/nssdb/cert9.db" ] || certutil -N -d "sql:$HOME/.pki/nssdb" --empty-password || return 1
  certutil -A -d "sql:$HOME/.pki/nssdb" -n "Hiro League" -t "C,," -i "$E2E_HOME/hiro.crt"
}
# The person's hiro as at their next sign-in: the service install put them in the hiro group, which this run's shell,
# signed in before that, doesn't have (the install area's signed_in)
hiro_next_sign_in() { sudo -n -E -u "$(id -un)" env PATH="$PATH" hiro "$@"; }
export -f browser_install chromium_install walk walk_https hiro_certificate trust_hiro hiro_next_sign_in
gate_first() { [ -n "$SKIP_WHY" ] || gate "$1"; }  # a skipped step keeps the reason the first gate gave

SINCE_E2E="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
SINCE_E2E_LOCAL="$(date '+%Y-%m-%d %H:%M:%S')"
if [ -z "${LAB_PASSWORD:-}" ] || [ -z "${NAME:-}" ]; then
  gate "it walks the household the onboarding area sets up, and that area didn't run before it"
fi

group "The browser"
step "Playwright (uv pip install)" ok "" 900 browser_install || gate_first "Playwright didn't install"
step "Chromium (playwright install)" ok "" 1800 chromium_install || gate_first "no headless browser on this machine"

check "the admin answers at $NAME.local" 120 admin_answers || gate_first "the admin doesn't answer"

# Https: the machine trusts Hiro's certificate as a person's computer does (Set up this device), then the two things a
# browser keeps for https. Nobody signs in for these, so they come first: a sign-in that fails skips none of them
group "Https, in the browser"
ANSWERS="$SKIP_WHY"
step "https on" ok "Https is on" 120 hiro_next_sign_in https on || gate_first "https isn't on"
step "the machine trusts Hiro's certificate" ok "" 300 trust_hiro || gate_first "the machine didn't take the certificate"
step "https opens with no warning; a recording, a copy" ok "recorded" 120 walk secure
HTTPS_ON="$SKIP_WHY"  # why the walk at https can't be, when it can't
gate "$ANSWERS"

group "The admin, in the browser"
step "the admin opens at $NAME.local" ok "the sign-in form shows" 120 walk opens
step "the owner signs in" ok "the dashboard shows" 120 walk sign-in "$OWNER" || gate_first "the owner couldn't sign in"
step "Providers shows the AI key (Scan environment)" ok "" 120 walk providers
GATED="$SKIP_WHY"  # steps.sh's gate: only the app's step is skipped when CodeHiro doesn't run
if [ -z "$GATED" ] && ! codehiro_runs >/dev/null 2>&1; then
  gate "CodeHiro doesn't run here: onboarding's CodeHiro steps say why"
fi
step "the Apps tile opens CodeHiro, signed in" ok "signed in" 300 walk app CodeHiro
gate "$GATED"

# The same walk at https
group "Signed in at https"
[ -n "$SKIP_WHY" ] || gate "$HTTPS_ON"
step "the owner signs in at https" ok "the dashboard shows" 120 walk_https sign-in "$OWNER" || gate_first "the owner couldn't sign in at https"
HTTPS_GATED="$SKIP_WHY"
if [ -z "$HTTPS_GATED" ] && ! codehiro_runs >/dev/null 2>&1; then
  gate "CodeHiro doesn't run here: onboarding's CodeHiro steps say why"
fi
step "the Apps tile opens CodeHiro from https, signed in" ok "signed in" 300 walk_https app CodeHiro
gate "$HTTPS_GATED"

check "problems in the logs" 300 bash -c "hiro_next_sign_in logs problems --since $SINCE_E2E --json | python3 '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo journalctl -u hiro --since '$SINCE_E2E_LOCAL' --no-pager | python3 '$BUNDLE/read_logs.py' service"
