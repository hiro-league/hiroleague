#!/usr/bin/env bash
# The one check, run before a commit and by a release (scripts/publish-pypi.sh runs it with --all and stops on a
# failure). Every Hiro repo has the same command, run from its root in Git Bash (hiro-docs
# standards/workflow/check-command.md):
#
#   ./scripts/check.sh          # the parts the change touched
#   ./scripts/check.sh --all    # every part (a release)
#   ./scripts/check.sh --serial # one part at a time
#
# The engine (when a part runs or is skipped, which run side by side, the summary) is build-kit/check-engine.sh, shared
# by every Hiro repo. The parts are HiroLeague's own, in five lanes that run side by side (the text before ":"; parts
# in one lane run in turn), every part even when one fails (exits 1 if any did, naming them):
#   - admin_frontend: generated files (preferences types and the features registry, made from hiroserver's code);
#   - admin_frontend: svelte-check;
#   - admin_frontend: unit tests (vitest);
#   - ui-kit: the shared UI kit's own check (svelte-check, ESLint, vitest);
#   - device_apps: the phone app (Flutter): its generated code, the analyzer (its types and lints) and its tests, the
#     wire format's fixtures (protocol/) among them; skipped where Flutter isn't installed (Simone);
#   - build-kit: the shared build, check and deploy scripts read by bash (`bash -n`: no syntax error reaches a deploy);
#   - build-kit: hiro-work's tests (build-kit/work: the environments' commands);
#   - hiroserver: the tested versions, uv.lock's, in the hiroleague package's pins (scripts/tested_versions.py);
#   - hiroserver: ruff, the lint rules every Hiro League repo follows (build-kit/ruff-rules.toml), on every package;
#   - hiroserver: the pytest suite, one part per area of the uv workspace, each with the packages it depends on (the
#     kit needs the SDK, which needs commons), so a change runs only the areas it reaches. The extension kit, the memory
#     library (hiro-memory) and hirocli run on every core with pytest-xdist (scripts/run-tests.sh: Ctrl-C won't stop
#     it, use Ctrl-Break or close the terminal; a running Hiro server may hold the venv's lock: `hiro stop` first).
#
# Without --all a part is skipped when its files are the same as on GitHub's dev (origin/dev), or as when it last
# passed here. Files nothing here checks (docs, *.md outside these folders...) never start a part.
#
# It installs nothing: admin_frontend's and ui-kit's packages come from `npm install` in each (first-time setup); `uv run` keeps the
# Python workspace in sync by itself, and `flutter pub get --enforce-lockfile` the phone app's packages, as its lock
# says.

BASE_BRANCH="origin/dev"
# shellcheck source=../build-kit/check-engine.sh
source "$(dirname "${BASH_SOURCE[0]}")/../build-kit/check-engine.sh" "$@"

part "admin_frontend: generated files" "admin_frontend hiroserver" \
    bash -c "cd '${REPO_ROOT}/admin_frontend' && npm run check:prefs-types && npm run check:features"
# The admin reads the UI kit as source ($kit: ui-kit/src/lib): a kit change checks the admin too (Ground B phase 3:
# before, a kit change that broke the admin passed)
part "admin_frontend: svelte-check" "admin_frontend ui-kit/src/lib" \
    bash -c "cd '${REPO_ROOT}/admin_frontend' && npm run check:svelte"
part "admin_frontend: unit tests" "admin_frontend ui-kit/src/lib" \
    bash -c "cd '${REPO_ROOT}/admin_frontend' && npm run test:unit"
# The shared UI kit (@hiroleague/ui): its own svelte-check, ESLint and tests. Every app reads ui-kit/src/lib as source,
# so a change there is checked here before it reaches them.
part "ui-kit: check" "ui-kit" \
    bash -c "cd '${REPO_ROOT}/ui-kit' && npm run check"
# The phone app: its generated code first (freezed, riverpod, drift: not in git), then Flutter's analyzer and its
# tests, with the wire format's schemas and fixtures it is tested against. Before, nothing ran them, and the 30-day
# phone fault got through (Ground B phase 3).
# Where Flutter isn't installed (Simone builds no phone app, and the deploy's check stopped on it) the part is skipped,
# and the output says so; it is never recorded as passed there.
if command -v flutter >/dev/null 2>&1; then
    part "device_apps: analyze and tests" "device_apps protocol" \
        bash -c "cd '${REPO_ROOT}/device_apps' && flutter pub get --enforce-lockfile && dart run build_runner build --delete-conflicting-outputs && flutter analyze && flutter test"
else
    echo "==> device_apps: analyze and tests: skipped, Flutter isn't installed here (the phone app is checked where it is)"
fi
# The apps' deploy, nightly check and check engine run from here on the server and the PC: a syntax error would stop
# every app's deploy.
part "build-kit: bash -n" "build-kit" \
    bash -c "cd '${REPO_ROOT}/build-kit' && for f in *.sh; do bash -n \"\$f\" || exit 1; done"
# hiro-work, the environments' commands (build-kit/work): its choices of ports, reserved repos and environment; and
# the core's server deploy's root helpers (deploy/, test_server_helpers.py). On every core (-n auto): its git tests on
# temporary repos took about 2 min one after another, 25 s side by side.
part "build-kit: hiro-work tests" "build-kit/work build-kit/check-engine.sh data.toml deploy/hiro-release deploy/hiro-db-snapshot" \
    bash -c "cd '${REPO_ROOT}/hiroserver' && uv run python -m pytest ../build-kit/work -q -p no:cacheprovider -n auto"
# An app's package (build-kit/package.py) and the test app it builds: the builder's own rules, and ruff over both
part "build-kit: package" "build-kit/package.py build-kit/test_package.py build-kit/test-app hiroserver/hiro-channel-sdk" \
    bash -c "cd '${REPO_ROOT}/hiroserver' && uv run ruff check ../build-kit/package.py ../build-kit/test_package.py ../build-kit/test-app/backend/src && uv run python -m pytest ../build-kit/test_package.py -q -p no:cacheprovider"
# The test lab's runner and scripts (build-kit/fresh-install): its own rules, ruff, and every shell script's syntax
# (the run scripts, the step contract, each area's); the run itself (a throwaway machine, minutes of downloads) is
# run by hand
part "build-kit: fresh install" "build-kit/fresh-install" \
    bash -c "cd '${REPO_ROOT}/hiroserver' && uv run ruff check ../build-kit/fresh-install && for f in \$(find ../build-kit/fresh-install -name '*.sh'); do bash -n \"\$f\" || exit 1; done && uv run python -m pytest ../build-kit/fresh-install -q -p no:cacheprovider"
# What every area reads: the workspace's own settings and lock, and the runner
ws="hiroserver/pyproject.toml hiroserver/uv.lock scripts/run-tests.sh"
# The tested versions (scripts/tested_versions.py): the hiroleague package's pins say what uv.lock says, and the lock
# is current with every pyproject
part "hiroserver: tested versions" "hiroserver/uv.lock hiroserver/pyproject.toml hiroserver/hiroleague hiroserver/hirocli/pyproject.toml scripts/tested_versions.py scripts/test_tested_versions.py"     bash -c "cd '${REPO_ROOT}/hiroserver' && uv run python ../scripts/tested_versions.py && uv run ruff check ../scripts/tested_versions.py ../scripts/test_tested_versions.py && uv run python -m pytest ../scripts/test_tested_versions.py -q -p no:cacheprovider"
# The lint every Hiro League repo follows (build-kit/ruff-rules.toml, which each app's pyproject extends too), over
# every package of the core
part "hiroserver: ruff" "hiroserver build-kit/ruff-rules.toml"     bash -c "cd '${REPO_ROOT}/hiroserver' && uv run ruff check"
# The SDK's tests read the wire format's schemas and fixtures (protocol/): a change there runs them (Ground B phase 3)
part "hiroserver: commons and SDK tests" "hiroserver/hiro-commons hiroserver/hiro-channel-sdk protocol ${ws}" \
    "${REPO_ROOT}/scripts/run-tests.sh" -q hiro-commons hiro-channel-sdk
part "hiroserver: extension kit tests" "hiroserver/hiro-extension-kit hiroserver/hiro-channel-sdk hiroserver/hiro-commons ${ws}" \
    "${REPO_ROOT}/scripts/run-tests.sh" -q -n auto hiro-extension-kit
part "hiroserver: memory library tests" "hiroserver/hiro-memory hiroserver/hiro-commons ${ws}"     "${REPO_ROOT}/scripts/run-tests.sh" -q -n auto hiro-memory
part "hiroserver: gateway and channels tests" "hiroserver/gateway hiroserver/channels hiroserver/hiro-channel-sdk hiroserver/hiro-commons ${ws}" \
    "${REPO_ROOT}/scripts/run-tests.sh" -q gateway channels
part "hiroserver: hirocli tests" "hiroserver/hirocli hiroserver/hiroleague hiroserver/knowledge hiroserver/hiro-memory hiroserver/hiro-channel-sdk hiroserver/hiro-commons ${ws}" \
    "${REPO_ROOT}/scripts/run-tests.sh" -q -n auto hirocli

# The core's tests run alone: onnxruntime's phantom Ctrl-C reaches every process in the console, and a Node check
# beside them dies of it (and the tests use every core and much of the memory)
CHECK_SOLO_LANES="hiroserver"
check_done
