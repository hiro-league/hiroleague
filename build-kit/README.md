# Build kit

The build, check and deploy files every Hiro app shares (HomeHiro, NetHiro, TrainHiro, StudyHiro): one copy, here,
that each app runs from its own folder with its own facts. A change to how apps are built, checked or deployed is one
edit here.

| File | What it is | Run by |
|---|---|---|
| `Dockerfile` | The app's image: the UI built and checked, the backend installed and checked, the image that runs, labelled with its commit, its version and the Hiro League release its kits come from, which it reads at start (`HIRO_VERSION`, `HIRO_BUILT_WITH`) | the app's `compose.yaml` (`dockerfile: ../hiroleague/build-kit/Dockerfile`) |
| `deploy.sh` | A deploy on the server: the image built (labelled with its commit, which `hiro-work deploy` reads from the running container as what runs, and handed its version and the release its kits come from, both from the version rule), the database copied, the migrations tried on a copy, the new version started, back to the previous one if it doesn't answer | the app's `deploy.sh` (the post-receive hook after `git push server main`) |
| `nightly-check.sh` | The nightly full check on the server (the Dockerfile's `fullcheck` target), reported to NetHiro's System health | the app's `deploy/nightly-check.sh` (aicam's timers) |
| `check-engine.sh` | The engine of every repo's `./scripts/check.sh`: when a part runs or is skipped (an app's parts name the core files they read, `@hiroleague:...`), lanes side by side (two at once, memory permitting; `--serial`, `--dry-run`), the summary with each part's time | every repo's `scripts/check.sh`, HiroLeague's too |
| `backend-check.sh` | The backend checks (ruff, pyright, import rules, pytest), the same on the PC and in the image | the app's `scripts/check.sh` and the Dockerfile's `check` stage |
| `package.py` | An app's package: its wheel, which the core installs with `uv tool install` as it is itself installed (`hiro extension install <wheel>`), with the built UI inside and two files in its module beside them, its manifest (`hiro-extension.toml`, written from the app's declaration: its build, the release it is built with and the core it needs, that release or newer) and every version its `uv.lock` pins (`hiro-constraints.txt`); the kits' wheels are written beside it, each stamped with the Hiro League release it is built from. `--core`: the core's own packages at a commit, every wheel stamped with its release, beside their constraints and `VERSION`, which the deploy hands to Simone and the fresh-install test bundles; its tests beside it (`test_package.py`) | `hiro-work deploy` (CodeHiro's package, the core's packages); the fresh-install test; by hand: `uv run --project hiroserver python build-kit/package.py <app folder>` (or `--core`) |
| `test-app/` | Hello (`example.hello`), the test app the core installs, upgrades and removes: the smallest app on the kit with a migration, a health path, its UI inside its package and a console script; never deployed, not in `apps.toml` | `package.py`, to build a package to install; `test-app/variants.py`, to build its test versions for an upgrade (0.1.1 good, 0.1.2 a failing migration, 0.1.3 never answers) |
| `fresh-install/` | The test lab's runner (`fresh.py`): the test areas picked run on throwaway machines (a new Windows Sandbox, a throwaway virtual machine on Simone per distribution, the macOS test VM on Simone put back to its snapshot, or a new WSL Ubuntu 24.04), from one bundle of one commit as it ships (the core's packages, built from its committed code, and that code for the `tests` area; Hello's wheels, the last release's version, CodeHiro's wheels for onboarding), machines side by side. An area is one script per system (`areas/<area>/`: `install`, the core, Hello and WhatsApp along a person's whole path, the Mac's ending with a restart; `tests`, the core's own test suites as the PC's check runs them, in a test environment of their own, each failed test with its lines and each test not run with why in the report, `suites.py`; `upgrade`, the last release from PyPI with a household on it, upgraded to the commit, its data kept; `onboarding`, today's first setup: the setup link the install prints, walked in a headless browser (Playwright, `e2e/browser.py`) through the welcome wizard to the dashboard (the owner, an AI provider, its models, hi to Hiro), then CodeHiro paired through the core; its AI provider is a stand-in for Ollama on the machine (`onboarding/ai_server.py`: no key, nothing paid); `e2e`, picked with onboarding, that household walked in the same browser: the admin at its name, the owner's sign-in, Providers, the Apps tile opening CodeHiro signed in; `upgrade` and `onboarding` each start from a machine with no core, `areas/core.sh`, `core.ps1`), on one step contract (`steps.sh`, `steps.ps1`: each step a name, what it expects, a time limit). Each machine is probed first (the cache, the clock, the internet); a failed step is a product failure inside an area and a machine fault in the machine's own life, by where it sits; a machine fault makes the machine fresh and tries it once more. Through its queue (`machines.py`, `lease.py`): a lease per machine, a file on its host naming its run, taken over only when that run is gone; the host's free memory checked before a machine starts, with a reserve for the house; a sweep of what runs left, before and after; old runs pruned. One report per run, `report.md` (systems by areas, naming the commit), and one result per machine, `result.md`, in `C:\hiro\test-packages\fresh\runs\<run>\`; its tests beside it | `hiro-work lab run <machine> ... [--areas ...]` (`windows`, `ubuntu-24.04`, `debian-13`, `mac`, `linux`, or `all`) when Michel asks, and `hiro-work lock-refresh`; packages come through a cache on Simone that downloads each file once (`--fresh`: straight from the internet) |
| `dev.ps1` | `.\dev` on the PC: packages installed, backend and UI started with live reload (env0's ports) | the app's `dev.ps1` |
| `git-hooks/` | Every Hiro repo's git hooks: `pre-commit` runs `./scripts/check.sh`, `post-checkout` warns when an env0 checkout leaves `dev`/`main` (hiro-docs `standards/workflow.md`, "Enforcement") | git, through each repo's `core.hooksPath`, set by `git-hooks/install.py` |
| `work/version_rule.py` | The version rule: a piece's version and build from its repo (its line in its version file, its patch and build from its release tags; a dev build of the next patch otherwise, `.dirty` with edits), and the stamp a build puts in a pyproject; stdlib and git only; its tests beside it | the packager, the deploy, `hiro-work up` (the versions each server is handed), an app's image build on Simone, the device app's `dev.sh` |
| `work/hiro_work.py` | `hiro-work`: the environments (env0 to env9), tasks and the repos they reserve, servers (and each repo's `.claude/launch.json` for the browser pane), merging (hiro-docs `standards/workflow.md`); its tests beside it | `C:\hiro\bin\hiro-work.cmd`; the core's check runs its tests |
| `work/data.py` | Data and real systems: env1 to env9's copy of env0's data, which reads the real systems but doesn't write or spend unless its switchboard says so (`hiro-work start --preset`/`--set`, `hiro-work switch`), and `hiro-work refresh-data` (live → env0, scrubbed on Simone) (hiro-docs `standards/workflow/data-and-systems.md`); its tests beside it | `hiro_work.py`; the core's check runs its tests |
| `work/apps.toml`, `work/apps.py` | The apps, one row each (repo, extension name, ports in the 7N00-7N49 block, folders and commands, settings database, own-address setting, live port): what hiro-work, the deploy and the data copies know about an app; a new app adds its row (hiro-docs `standards/new-extension.md`) | `hiro_work.py`, `deploy.py`, `data.py` |
| `work/pair_apps.py` | Pairs apps with an environment's running core (a fresh code, then the SDK), run by `hiro-work up` in the core's own environment for each app whose key that core doesn't know | `hiro-work up` |
| `work/relay.py` | The PC's helper for CodeHiro's environment cards: asks CodeHiro every few seconds (with the Work key) for the cards' Up and Down, and runs each as `hiro-work up`/`down` in the environment's window (only up and down, an environment 0 to 5, known server names); every minute it says which repos each environment has changed (a `changes` event, only when it differs) and hands CodeHiro the PC's skills when one changed (`skills.py`); one helper at a time (it holds `C:\hiro\run\relay.lock`); `--install` puts the shortcut "Hiro League work relay" in the Windows user's Startup folder | the Startup shortcut, at logon |
| `work/skills.py` | The skills made for Claude on the PC (Michel's own and each project's in env0), read and sent whole to CodeHiro's Skills page with the Work key; by hand it lists what it would send; its tests beside it | `relay.py`; the core's check runs its tests |
| `work/deploy.py` | `hiro-work deploy`: the deploy (what GitHub and live lack, live being what runs: each app's container label, the core's current release; a repo whose last deploy failed is deployed again; the pushes, the core's deploy first, then the apps', aicam's and hiro-docs' side by side, each through its own deploy, a check of each, one report; hiro-docs `standards/workflow.md`, "The deploy"). It asks nothing (Michel's word in the session is the go), runs in a tab of the one `hiro-deploy` window, one deploy at a time (a lock that names its process), and `--stop` ends a stuck one; its tests beside it | `hiro-work deploy`, when Michel says; the core's check runs its tests |
| `work/lab.py` | `hiro-work lab`: the test lab (the plan "Test lab"). `run` runs the areas picked (`--areas`) on the machines named, from an environment's checkout (env0 by default), and ends in one report, `status` says who holds each machine and each host's free memory, `sweep` makes fresh what runs left and prunes old runs, `release` gives back a machine a run kept (`--keep`); its tests beside it | `hiro-work lab`, when Michel asks; the core's check runs its tests |
| `work/stages.py` | A deploy's stages, read from its output as the deploy streams it (the checks and each part, the image build and the tests in it, the migrations' trial, the start), each timed for CodeHiro's Work area; a deploy script's new line gets a row here | `work/deploy.py`, for each deploy |
| `work/ship.py` | The sender: posts `events.jsonl`'s new lines to CodeHiro's Work area with the key in `C:\hiro\secrets\work.key` (hiro-docs `standards/workflow.md`, "Tracking"); its tests beside it | Started by hiro-work (the deploy too) and `check_events.py` whenever they write an event; the core's check runs its tests |
| `work/check_events.py` | A check's parts as Work events, of the task that reserves the repo in its environment (hiro-docs `standards/workflow.md`, "Tracking"); its tests beside it | `check-engine.sh`, as each part starts and ends; writes nothing outside `C:\hiro` |

The UI kit has the two frontend pieces: `ui-kit/scripts/kit-sync.mjs` (each app's `npm run kit`) and
`ui-kit/src/lib/eslint-preset.js` (each app's `eslint.config.js`).

## An app's facts: `app.env`

Each app has an `app.env` at its root, read by everything here (bash `source`, PowerShell, and Docker Compose's
`env_file`, which gives the running container `APP` and `APP_PORT`):

```bash
APP=homehiro                 # the Python package, the image (homehiro:local), the container, the compose service
APP_NAME=HomeHiro            # as people read it
APP_PORT=8100                # where it listens on the server, loopback only (hiroleague.py SITE_PORT says the same)
START_PATIENCE=30            # seconds a new version may take to answer after a deploy (plus twice its migrations)
DEV_PORT=7003                # the backend in .\dev: env0's port (hiro-docs standards/workflow.md, Ports)
DEV_UI_PORT=7004             # the UI in .\dev (the one to open)
BACKEND_CHECKS="ruff pytest" # what backend-check.sh runs: ruff, pyright, imports, pytest
```

## What each app keeps

- `app.env`, `compose.yaml` (its volumes, environment and network: its own), `.dockerignore`, `deploy/post-receive`.
- `deploy.sh`, `deploy/nightly-check.sh`, `dev.ps1`: a few lines that run the copy here from the app's folder.
- `scripts/check.sh`: its parts (what it checks), on the engine here.
- Its `predeploy.py` (`python -m <app>.predeploy snapshot|trial|restore|settled`), the backend kit's unless it has more
  to copy (HomeHiro's streams.db).

## Where it runs

The app's repo sits beside the HiroLeague checkout: `../hiroleague` from the app's root, on the PC and on the server
(`~/hiroleague`, refreshed by the core's deploy). So **a change here reaches every app's next deploy and nightly check**:
deploy the core first, then each app, and run each app's `./scripts/check.sh --all` before (a change here starts an app's
check by itself only for `backend-check.sh`, which each app's backend part names). HiroLeague's own check reads each
`build-kit/*.sh` with `bash -n` (part "build-kit: bash -n") and runs `work/`'s tests (part "build-kit: hiro-work
tests").

## The git hooks

`git-hooks/install.py` points every repo's `core.hooksPath` at env0's copy of `git-hooks/`
(`C:/hiro/env0/hiroleague/build-kit/git-hooks`, the core folder every repo reads the build kit from). env1 to env9 are
worktrees of env0's repos and share their config, so one setting per repo covers every environment. `hiro-work init`
runs it when it makes an environment; by hand, `--check` lists which repos have them and `--remove` takes them off.

- **`pre-commit`** runs the repo's own `.git/hooks/pre-commit` first, when it has one (the core's pre-commit framework
  hook), then `hiro-work fresh` (no working task reserves the repo in its environment: the commit stops; other open
  tasks on it are named; the environment's other repos move up to env0's), then `./scripts/check.sh` when the repo
  has one (aicam and hiro-docs don't). Parts that passed on these files
  are skipped, so a checked change commits in seconds. `git commit --no-verify` skips it (hiro-docs `standards/workflow.md`,
  "Enforcement"; `hiro-work pause` uses it for its WIP commit).
- **`post-checkout`** warns when a branch checkout in `C:\hiro\env0` leaves the repo's main branch.
- **No push hook:** pushes go through the deploy (`hiro-work deploy`).
- The check reads the working tree, not the staged files: a commit that stages only part of a file is checked as the
  whole file stands.
