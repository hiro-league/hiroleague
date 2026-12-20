#!/usr/bin/env bash
# The onboarding area on the Mac (sourced by run-mac.sh, on steps.sh): a new household's first setup as it is today:
# the core and its service under the household's name, then the one setup link the install printed, opened in a headless
# browser: the welcome wizard (the owner, an AI provider, its models, hi to Hiro) to the dashboard, then CodeHiro
# installed and paired through the core, and its page answering at its name (setup.sh).
#
# It starts from a machine with no core (areas/core.sh): an earlier area's core is taken away first. The password
# is made here and never kept. The AI provider is a stand-in for Ollama on the machine (ai_server.py): no key, nothing
# paid. One part: no restart of the Mac. macOS's /usr/bin/python3 asks to install Xcode's tools, so the helpers run on
# uv's Python (a_python).
[ "$PART" = path ] || return 0  # one part: nothing after a restart
# shellcheck source=../core.sh
. "$BUNDLE/areas/core.sh"
# shellcheck source=setup.sh
. "$BUNDLE/areas/onboarding/setup.sh"
export UV_HTTP_TIMEOUT=1800  # the cache answers a first download only once it has it all

chromium_install() {  # the headless Chromium alone (a Mac needs no other library)
  "$E2E_HOME/venv/bin/python" -m playwright install --only-shell chromium
}
export -f chromium_install

# This area's own span (an earlier area's logs go with its core)
SINCE="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
check "no core left from an earlier area" 900 clear_core || gate "an earlier area's core couldn't be taken away"
step "uv" ok "" 600 sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
step "core (uv tool install)" ok "" 3600 uv tool install --python 3.12 --find-links "$CORE" \
  --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" \
  || gate "the core didn't install"
step "service install, named $NAME" ok "" 900 sudo "$(command -v hiro)" service install --name "$NAME" \
  || gate "the service didn't install"
setup_steps

check "problems in the logs" 300 sh -c "hiro logs problems --since $SINCE --json | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' problems"
check "service log has no error" 300 sh -c "sudo cat '$CORE_HOME/logs/hiro.log' | uv run --no-project --python 3.12 python '$BUNDLE/read_logs.py' service"
