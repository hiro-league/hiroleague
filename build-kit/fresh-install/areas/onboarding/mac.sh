#!/usr/bin/env bash
# The onboarding area on the Mac (sourced by run-mac.sh, on steps.sh): a new household's first setup as it
# is today, in the terminal, the way the core's own words lead a person: the core and its service under the
# household's name, the owner's sign-in (`hiro people owner`, which the core names when nobody signs in), an AI key
# as `hiro service install`'s next steps say (the secrets file, a restart, the admin's Scan environment), then
# CodeHiro installed and paired through the core, and its page answering at its name.
#
# It starts from a machine with no core (areas/core.sh): an earlier area's core is taken away first. The password
# is made here and typed at the terminal (typed.py), never kept; the key is no real one: stored, never used. One part:
# no restart of the Mac. An Intel Mac takes the install area's two workarounds (torch and onnxruntime's last Intel
# builds); macOS's /usr/bin/python3 asks to install Xcode's tools, so the helpers run on uv's Python (a_python).
[ "$PART" = path ] || return 0  # one part: nothing after a restart
# shellcheck source=../core.sh
. "$BUNDLE/areas/core.sh"
export UV_HTTP_TIMEOUT=1800  # the cache answers a first download only once it has it all
NAME="${HIRO_FRESH_NAME:?the runner names the core: machines.py}"  # the machine's core: <name>.local
OWNER="owner"
HERE="$BUNDLE/areas/onboarding"
CODEHIRO="$(ls "$BUNDLE"/codehiro/codehiro-*.whl 2>/dev/null | head -1)"
LAB_PASSWORD="$(a_password)"
export NAME OWNER HERE LAB_PASSWORD

admin_answers() {  # the admin answers at the core's name, through the front door (up to a minute after a start)
  for _ in $(seq 30); do
    curl -s -o /dev/null -w '%{http_code}\n' --resolve "$NAME.local:80:127.0.0.1" "http://$NAME.local/api/auth/me" |
      grep -E '^200' && return 0
    sleep 2
  done
  return 1
}

add_key() {  # as a person edits the secrets file (`sudoedit`): one line added
  local file
  file="$(secrets_file)"
  echo "the secrets file: $file"
  [ -n "$file" ] && echo "OPENAI_API_KEY=sk-lab-not-a-real-key" | sudo tee -a "$file" >/dev/null
}

restart_service() {  # the install's own next step 2 ("Load them:"), run as it was printed
  echo "the install's next step: ${1:-none}"
  [ -n "$1" ] || { echo "no \"Load them:\" line in the install's output"; return 1; }
  sh -c "$1"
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
export -f admin_answers add_key restart_service codehiro_runs codehiro_answers

# This area's own span (an earlier area's logs go with its core)
SINCE="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
check "no core left from an earlier area" 900 clear_core || gate "an earlier area's core couldn't be taken away"
step "uv" ok "" 600 sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
if [ "$INTEL" = yes ]; then
  printf 'torch==2.2.2\nonnxruntime==1.23.2\n' >"$BUNDLE/intel-mac-overrides.txt"
  step "core (uv tool install, Intel overrides)" ok "" 3600 uv tool install --python 3.12 \
    --overrides "$BUNDLE/intel-mac-overrides.txt" --find-links "$CORE" --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" \
    || gate "the core didn't install"
else
  step "core (uv tool install)" ok "" 3600 uv tool install --python 3.12 --find-links "$CORE" \
    --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" \
    || gate "the core didn't install"
fi
step "service install, named $NAME" ok "" 900 sudo "$(command -v hiro)" service install --name "$NAME" \
  || gate "the service didn't install"
check "the admin answers at $NAME.local" 120 admin_answers || gate "the admin doesn't answer"
check "nobody signs in yet" 60 a_python "$HERE/admin.py" "$NAME" nobody

step "the owner's sign-in (hiro people owner)" ok "signs in to the admin as" 300 a_python "$HERE/typed.py" \
  --answer Password LAB_PASSWORD --answer Repeat LAB_PASSWORD -- hiro people owner --name "Lab Owner" --as "$OWNER" \
  || gate "the owner's sign-in wasn't set"
check "the owner signs in to the admin" 60 a_python "$HERE/admin.py" "$NAME" sign-in "$OWNER"

step "an AI key in the secrets file" ok "" 60 add_key
# What a person reads in the install's output: its next step 2, the restart that loads the keys (never `hiro service
# stop` then `start`: on the Mac the stop returns before the server has ended, and the start then finds it running)
RESTART="$(sed -n 's/^ *2\. *Load them: *//p' "$(ls -t "$RESULTS"/logs/*service-install* 2>/dev/null | head -1)" | tail -1)"
step "the service restarted, as its next steps say" ok "" 300 restart_service "$RESTART" \
  || gate "the service didn't start again"
check "the admin answers after the restart" 120 admin_answers
step "Scan environment (the admin's button)" ok "" 120 a_python "$HERE/admin.py" "$NAME" scan-env "$OWNER"
check "the AI key is stored" 60 sh -c 'hiro provider list | tee /dev/stderr | grep -q openai'

[ -n "$CODEHIRO" ] || gate "the bundle has no CodeHiro wheel"
if [ "$INTEL" = yes ]; then
  # CodeHiro's lock pins a cryptography with no build for an Intel Mac (run-mac.sh: no Mac Hiro League supports), and
  # nothing here may build one: its install fails, a known limit, and it is removed as the core then says
  step "CodeHiro install (an Intel Mac, which its cryptography has no build for)" fails ".cryptography. because building from source is disabled" \
    1800 hiro extension install "$CODEHIRO" --approve
  step "CodeHiro removed, as the core says" ok "" 600 hiro extension remove code
else
  step "CodeHiro install (paired through the core)" ok "it runs and is paired" 1800 hiro extension install "$CODEHIRO" --approve \
    || gate "CodeHiro didn't install"
  check "CodeHiro runs" 120 codehiro_runs
  check "CodeHiro answers at its name" 120 codehiro_answers
fi

check "problems in the logs" 300 sh -c "hiro logs problems --since $SINCE --json | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo cat '$CORE_HOME/logs/hiro.log' | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' service"
