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

copy_core() { rm -rf "$TESTS" && cp -R "$BUNDLE/hiroleague" "$TESTS" && du -sh "$TESTS"; }
# torch and onnxruntime no longer ship for an Intel Mac (run-mac.sh, INTEL): the test environment takes their last
# Intel builds, as the install area's core does, so the lock's check allows those two
intel_overrides() {
  printf '\n[tool.uv]\noverride-dependencies = ["torch==2.2.2", "onnxruntime==1.23.2"]\n' >>"$TESTS/hiroserver/pyproject.toml" &&
    tail -3 "$TESTS/hiroserver/pyproject.toml"
}
export -f copy_core intel_overrides

group "The test environment"
step "uv" ok "" 600 sh -c 'command -v uv || curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
check "the core's tree copied out" 300 copy_core || gate "the core's tree wasn't copied"
ALLOW=()
if [ "$INTEL" = yes ]; then
  check "Intel Mac overrides (torch, onnxruntime)" 30 intel_overrides || gate "the Intel Mac's overrides weren't set"
  ALLOW=(--allow torch,onnxruntime)
fi
step "test environment (uv sync)" ok "" 3600 sh -c 'cd "$TESTS/hiroserver" && uv sync --python 3.12' \
  || gate "the test environment didn't install"
check "the lock's versions" 120 "$PY" "$BUNDLE/suites.py" lock "$BUNDLE/hiroleague/hiroserver/uv.lock" \
  "$TESTS/hiroserver/uv.lock" ${ALLOW[@]+"${ALLOW[@]}"}  # an empty array under set -u: macOS's bash is 3.2
group "The suites"
while IFS='|' read -r key name limit _ _; do
  step "$name" ok "" "$limit" "$PY" "$BUNDLE/suites.py" run "$TESTS" mac "$key"
done < <(grep -v '^#' "$BUNDLE/areas/tests/suites.txt")
