#!/usr/bin/env bash
# The end-to-end area on the Mac (sourced by run-mac.sh, on steps.sh): the household the onboarding area just set up,
# walked in a headless browser as its owner walks it: the admin opens at the core's name, the owner signs in through
# its form, Providers shows the AI provider kept in setup, and the dashboard's Apps tile opens CodeHiro's page, signed in through
# HiroLeague's one sign-in. One part: no restart of the Mac.
#
# It runs right after the onboarding area, in the same run (machines.pick_areas holds them together), on its core:
# NAME, OWNER and LAB_PASSWORD are onboarding's, and so are the browser (walk, BROWSER_READY), whether the household's
# setup is done (SETUP_DONE) and the checks it reuses (onboarding/setup.sh).
[ "$PART" = path ] || return 0  # one part: nothing after a restart

SINCE_E2E="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
if [ -z "${LAB_PASSWORD:-}" ] || [ -z "${NAME:-}" ]; then
  gate "it walks the household the onboarding area sets up, and that area didn't run before it"
fi

[ -n "${BROWSER_READY:-}" ] || gate_first "the onboarding area couldn't install its browser"

check "the admin answers at $NAME.local" 120 admin_answers || gate_first "the admin doesn't answer"

# Https is on for the walk below, which stays at http: both addresses answer. The walk at https is Linux's and Windows':
# from Sequoia on macOS takes a trusted certificate only from a person at its screen ("NO (-60005)" to a script, as root
# too), and a browser told to ignore that would prove nothing. https itself is checked by the install area (https.py)
step "https on" ok "Https is on" 120 hiro https on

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

check "problems in the logs" 300 sh -c "hiro logs problems --since $SINCE_E2E --json | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo cat '$CORE_HOME/logs/hiro.log' | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' service"
