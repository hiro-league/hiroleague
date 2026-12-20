#!/usr/bin/env bash
# The upgrade area on a Linux machine (sourced by run-linux.sh, on steps.sh): the core's last release installed as a
# person installed it then (from PyPI, through the cache), a household made on it (its workspace, a character, an AI
# key), then the core upgraded to the commit under test with the command `hiro upgrade` runs, and the household back
# with its data on the new core.
#
# The release is the newest version tag that PyPI holds (fresh.py writes it in RELEASE). It starts from a machine with
# no core (areas/core.sh): an earlier area's core is taken away first. The key is no real one: stored unchecked, never
# used.
# shellcheck source=../core.sh
. "$BUNDLE/areas/core.sh"
RELEASE="$(tr -d '\r\n' <"$BUNDLE/RELEASE")"
COMMIT="$(tr -d '\r\n' <"$BUNDLE/COMMIT")"
BEFORE="$RESULTS/household-on-$RELEASE.json"
HOUSEHOLD="$BUNDLE/areas/upgrade/household.py"

# 0.2.0 stores a key in the system's keyring; where none answers (a Linux server, the Mac's keychain over SSH) its error
# message itself crashed (a TypeError, fixed since): a known issue of the release, after which the key is only in the
# environment, as it was for a person there. The household then has no key to keep, and household.py asks for none
release_key() {
  out="$(env OPENAI_API_KEY=sk-lab-not-a-real-key hiro provider scan-env --import-keys 2>&1)"
  printf '%s\n' "$out"
  case "$out" in *"Imported 1"*) return 0 ;; esac
  case "$out" in *"unexpected keyword argument 'provider_id'"*)
    echo "a known issue of the release: no keyring answers here, and its error crashed; the key stays in the environment"
    return 0 ;;
  esac
  return 1
}
export -f release_key

check "no core left from an earlier area" 900 clear_core || gate "an earlier area's core couldn't be taken away"
step "uv" ok "" 600 sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh' || gate "uv didn't install"
# The documented Linux install: the processor-only torch, never PyPI's with NVIDIA's ~2 GB
step "release $RELEASE (uv tool install)" ok "" 3600 uv tool install --python 3.12 --torch-backend cpu "hiroleague==$RELEASE" \
  || gate "the release didn't install"
step "workspace setup (release)" ok "" 600 hiro workspaces setup --non-interactive --skip-autostart \
  || gate "the release's setup failed"
step "start (release)" ok "" 300 hiro start || gate "the release didn't start"
step "a character (release)" ok "lab-friend" 120 hiro character create lab-friend "Lab Friend" --description "made on the release"
step "an AI key (release)" ok "" 120 release_key
check "its household read (release)" 120 a_python "$HOUSEHOLD" record "$BEFORE" || gate "the household on the release couldn't be read"
step "stop (release)" ok "" 300 hiro stop

UPGRADED="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"  # set even when skipped: `set -u` ends the run on an unset one
# `hiro upgrade`'s own command for a Linux install (tools/server.py): the commit isn't on PyPI, so it comes from the
# bundle, as the core does
step "upgrade to $COMMIT" ok "" 3600 uv tool install --upgrade --reinstall --python 3.12 --torch-backend cpu \
  --find-links "$CORE" --constraints "$CORE/hiro-constraints.txt" "$CORE_WHEEL" || gate "the upgrade didn't install"
check "torch is still the processor-only build" 120 sh -c '"$(uv tool dir)/hiroleague/bin/python" -c "import torch, sys; sys.exit(not torch.__version__.endswith(\"+cpu\"))"'
check "the commit's core is the one on the PATH" 60 hiro people --help  # the release has no people
step "start after the upgrade" ok "" 300 hiro start || gate "the core didn't start after the upgrade"
check "the household is back with its data" 120 a_python "$HOUSEHOLD" same "$BEFORE"
step "still http alone: https is off" ok "There is no certificate" 120 hiro https status
check "the family list is there (new on this core)" 120 hiro people list
[ -n "$SKIP_WHY" ] || sleep 60  # a server that fails after its start ends in this time
check "the server still runs after 60 s" 60 sh -c 'hiro status | tee /dev/stderr | grep -Eq "Server running +yes"'
check "no problems since the upgrade" 300 sh -c "hiro logs problems --since $UPGRADED --json | python3 '$BUNDLE/read_logs.py' problems"
