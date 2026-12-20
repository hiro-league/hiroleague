#!/usr/bin/env bash
# The onboarding area on a Linux machine (sourced by run-linux.sh, on steps.sh): a new household's first setup as it
# is today: the core and its service under the household's name, then the one setup link the install printed, opened in
# a headless browser: the welcome wizard (the owner, an AI provider, its models, hi to Hiro) to the dashboard, then
# CodeHiro installed and paired through the core, and its page answering at its name (setup.sh).
#
# It starts from a machine with no core (areas/core.sh): an earlier area's core is taken away first. The password
# is made here and never kept. The AI provider is a stand-in for Ollama on the machine (ai_server.py): no key, nothing
# paid.
# shellcheck source=../core.sh
. "$BUNDLE/areas/core.sh"
# shellcheck source=setup.sh
. "$BUNDLE/areas/onboarding/setup.sh"

chromium_install() {  # the headless Chromium alone, and the libraries it needs (Playwright asks apt, through sudo)
  # Playwright's own Node needs libatomic before it can install anything, and Ubuntu's minimal image lacks it
  sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends libatomic1 &&
    "$E2E_HOME/venv/bin/python" -m playwright install --with-deps --only-shell chromium
}
export -f chromium_install

# This area's own span: the journal keeps an earlier area's service lines
SINCE="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
SINCE_LOCAL="$(date '+%Y-%m-%d %H:%M:%S')"
check "no core left from an earlier area" 900 clear_core || gate "an earlier area's core couldn't be taken away"
step "uv" ok "" 600 sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
step "core (uv tool install)" ok "" 3600 uv tool install --python 3.12 --torch-backend cpu \
  --find-links "$CORE" --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" \
  || gate "the core didn't install"
step "service install, named $NAME" ok "" 900 sudo "$(command -v hiro)" service install --name "$NAME" \
  || gate "the service didn't install"
setup_steps

check "problems in the logs" 300 sh -c "hiro logs problems --since $SINCE --json | python3 '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo journalctl -u hiro --since '$SINCE_LOCAL' --no-pager | python3 '$BUNDLE/read_logs.py' service"
