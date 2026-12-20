#!/usr/bin/env bash
# The onboarding area's steps on Linux and the Mac alike (sourced by linux.sh and mac.sh, on steps.sh and core.sh),
# from the installed service on: the setup link the install printed, walked in a headless browser to the dashboard,
# then CodeHiro paired through the core. Each system's script installs the core and its service first, and defines,
# exported:
#   chromium_install    the headless Chromium and what it needs on this system
# It leaves for the e2e area: NAME, OWNER, LAB_PASSWORD, the browser (walk, E2E_HOME), BROWSER_READY once the browser
# is in, and SETUP_DONE once the wizard has ended on the dashboard.
NAME="${HIRO_FRESH_NAME:?the runner names the core: machines.py}"  # the machine's core: <name>.local
OWNER="owner"  # the sign-in name; the wizard makes it from the name typed there, Owner
HERE="$BUNDLE/areas/onboarding"
CODEHIRO="$(ls "$BUNDLE"/codehiro/codehiro-*.whl 2>/dev/null | head -1)"
LAB_PASSWORD="$(a_password)"
E2E="$BUNDLE/areas/e2e"  # browser.py and the browser's version are the e2e area's
E2E_HOME="$HOME/hiro-e2e"
E2E_STATE="$E2E_HOME/session.json"  # the browser's sign-in between steps, never in the results
BROWSER_READY=""
SETUP_DONE=""
export NAME OWNER HERE LAB_PASSWORD E2E E2E_HOME E2E_STATE

admin_answers() {  # the admin answers at the core's name, through the front door (up to a minute after a start)
  for _ in $(seq 30); do
    curl -s -o /dev/null -w '%{http_code}\n' --resolve "$NAME.local:80:127.0.0.1" "http://$NAME.local/api/auth/me" |
      grep -E '^200' && return 0
    sleep 2
  done
  return 1
}

setup_link() {  # the setup link the install printed, at the core's name (what a person opens)
  grep -ohE "http://$NAME\.local/welcome#[A-Za-z0-9_-]+" "$(ls -t "$RESULTS"/logs/*service-install* | head -1)" | tail -1
}
setup_link_printed() {
  local link
  link="$(setup_link)"
  [ -n "$link" ] || { echo "no setup link at $NAME.local in the install's output"; return 1; }
  echo "${link%%#*}#..."
}

browser_install() {  # Playwright, in its own environment
  uv venv --allow-existing --python 3.12 "$E2E_HOME/venv" &&
    uv pip install --python "$E2E_HOME/venv" -r "$E2E/requirements.txt"
}

walk() {  # one step in the browser (browser.py)
  "$E2E_HOME/venv/bin/python" "$E2E/browser.py" "$NAME" "$@"
}

codehiro_runs() {
  hiro extension list --json | a_python -c '
import json, sys
rows = [r for r in json.load(sys.stdin)["installs"] if r["key"] == "code"]
print(rows)
sys.exit(0 if rows and rows[0]["running"] is True else 1)'
}

codehiro_answers() {  # its page, at the name it claimed, through the front door
  local site
  hiro extension names
  site="$(hiro extension names | grep -oE '\bcode\.[a-z0-9.-]+\.local\b' | head -1)"
  [ -n "$site" ] || { echo "CodeHiro claimed no name"; return 1; }
  curl -s -o /dev/null -w "http://$site/api/health: HTTP %{http_code}\n" --resolve "$site:80:127.0.0.1" \
    "http://$site/api/health" | tee /dev/stderr | grep -q 'HTTP 200'
}
export -f admin_answers setup_link setup_link_printed browser_install walk codehiro_runs codehiro_answers

gate_first() { [ -n "$SKIP_WHY" ] || gate "$1"; }  # a skipped step keeps the reason the first gate gave

# setup_steps: from the installed service to CodeHiro's page
setup_steps() {
  check "the admin answers at $NAME.local" 120 admin_answers || gate_first "the admin doesn't answer"
  check "the install printed the setup link" 60 setup_link_printed || gate_first "there is no setup link to open"
  if [ -z "$SKIP_WHY" ]; then
    SETUP_LINK="$(setup_link)"
    export SETUP_LINK
    use_next_sign_in || gate "the person's hiro couldn't be wrapped"
  fi

  group "The browser"
  step "Playwright (uv pip install)" ok "" 900 browser_install || gate_first "Playwright didn't install"
  step "Chromium (playwright install)" ok "" 1800 chromium_install || gate_first "no headless browser on this machine"
  [ -n "$SKIP_WHY" ] || BROWSER_READY=yes

  group "The welcome wizard"
  # The household's AI server (ai_server.py says why): beside the steps until the machine goes, as Ollama would be. The
  # whole background shell leaves the run's output (exec): redirecting the command alone kept it open, and who reads
  # the run (an SSH session) waited for the server to end
  if [ -z "$SKIP_WHY" ]; then
    (exec >"$RESULTS/ai-server.log" 2>&1 </dev/null; a_python "$HERE/ai_server.py") &
  fi
  check "the stand-in for Ollama answers" 60 a_python "$HERE/ai_server.py" --check || gate_first "the wizard has no AI server to add"
  step "nobody can sign in yet" ok "nobody can sign in yet" 120 walk nobody
  step "the setup link makes the owner" ok "is the owner, signed in" 120 walk owner Owner || gate_first "there is no owner"
  step "Ollama, its models, hi to Hiro, the dashboard" ok "the dashboard shows" 240 walk ai || gate_first "the wizard didn't end"
  step "nothing needed is left (hiro setup)" ok "Every needed item is done" 60 hiro setup || gate_first "setup isn't done"
  [ -n "$SKIP_WHY" ] || SETUP_DONE=yes

  group "CodeHiro"
  [ -n "$CODEHIRO" ] || gate_first "the bundle has no CodeHiro wheel"
  step "CodeHiro install (paired through the core)" ok "it runs and is paired" 1800 hiro extension install "$CODEHIRO" --approve \
    || gate_first "CodeHiro didn't install"
  check "CodeHiro runs" 120 codehiro_runs
  check "CodeHiro answers at its name" 120 codehiro_answers
  group ""
}
