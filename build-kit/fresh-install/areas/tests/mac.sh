#!/usr/bin/env bash
# The tests area on the Mac (sourced by run-mac.sh, on steps.sh; one part, no restart): the core's own test suites, as
# the PC's check runs them, in a copy of the core's tree with a test environment of its own: uv (there already when
# the install area ran), the copy, its environment from the lock (`uv sync`, through the package cache), the lock's
# versions kept, then each suite of areas/tests/suites.txt a step (suites.py). A failed test is a product failure,
# with its lines in the report; a test that can't pass here, or that the code skips, is named there with why.
TESTS="$HOME/hiro-tests"  # never the bundle itself: the install area installs the core from it
PY="$TESTS/hiroserver/.venv/bin/python"
export TESTS
export UV_HTTP_TIMEOUT=1800  # the cache answers a first download only once it has it all

copy_core() { rm -rf "$TESTS" && cp -R "$CORE_CODE" "$TESTS" && du -sh "$TESTS"; }
export -f copy_core

group "The test environment"
step "uv" ok "" 600 sh -c 'command -v uv || curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
check "the core's tree copied out" 300 copy_core || gate "the core's tree wasn't copied"
step "test environment (uv sync)" ok "" 3600 sh -c 'cd "$TESTS/hiroserver" && uv sync --python 3.12' \
  || gate "the test environment didn't install"
check "the lock's versions" 120 "$PY" "$BUNDLE/suites.py" lock "$CORE_CODE/hiroserver/uv.lock" \
  "$TESTS/hiroserver/uv.lock"
group "The suites"
while IFS='|' read -r key name limit _ _ _; do  # six fields a line: suites.txt
  step "$name" ok "" "$limit" "$PY" "$BUNDLE/suites.py" run "$TESTS" mac "$key"
done < <(grep -v '^#' "$BUNDLE/areas/tests/suites.txt")
