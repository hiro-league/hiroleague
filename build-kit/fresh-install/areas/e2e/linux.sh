#!/usr/bin/env bash
# The end-to-end area on a Linux machine (sourced by run-linux.sh, on steps.sh): the household the onboarding area
# just set up, walked in a headless browser as its owner walks it: the admin opens at the core's name, the owner signs
# in through its form, Providers shows the AI provider kept in setup, and the dashboard's Apps tile opens CodeHiro's page, signed in
# through HiroLeague's one sign-in.
#
# It runs right after the onboarding area, in the same run (machines.pick_areas holds them together), on its core:
# NAME, OWNER and LAB_PASSWORD are onboarding's, and so are the browser (walk, BROWSER_READY), whether the household's
# setup is done (SETUP_DONE) and the checks it reuses (onboarding/setup.sh).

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
export -f walk_https hiro_certificate trust_hiro

SINCE_E2E="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
SINCE_E2E_LOCAL="$(date '+%Y-%m-%d %H:%M:%S')"
if [ -z "${LAB_PASSWORD:-}" ] || [ -z "${NAME:-}" ]; then
  gate "it walks the household the onboarding area sets up, and that area didn't run before it"
fi

[ -n "${BROWSER_READY:-}" ] || gate_first "the onboarding area couldn't install its browser"

check "the admin answers at $NAME.local" 120 admin_answers || gate_first "the admin doesn't answer"

# Https: the machine trusts Hiro's certificate as a person's computer does (Set up this device), then the two things a
# browser keeps for https. Nobody signs in for these, so they come first: a sign-in that fails skips none of them
group "Https, in the browser"
ANSWERS="$SKIP_WHY"
step "https on" ok "Https is on" 120 hiro https on || gate_first "https isn't on"
step "the machine trusts Hiro's certificate" ok "" 300 trust_hiro || gate_first "the machine didn't take the certificate"
step "https opens with no warning; a recording, a copy" ok "recorded" 120 walk secure
HTTPS_ON="$SKIP_WHY"  # why the walk at https can't be, when it can't
gate "$ANSWERS"
[ -n "${SETUP_DONE:-}" ] || gate_first "the onboarding area didn't finish the household's setup"

group "The admin, in the browser"
step "the admin opens at $NAME.local" ok "the sign-in form shows" 120 walk opens
step "the owner signs in" ok "the dashboard shows" 120 walk sign-in "$OWNER" || gate_first "the owner couldn't sign in"
step "Providers shows the AI provider online" ok "" 120 walk providers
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

check "problems in the logs" 300 sh -c "hiro logs problems --since $SINCE_E2E --json | python3 '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo journalctl -u hiro --since '$SINCE_E2E_LOCAL' --no-pager | python3 '$BUNDLE/read_logs.py' service"
