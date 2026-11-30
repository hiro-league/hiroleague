#!/usr/bin/env bash
# One throwaway virtual machine on Simone, run by fresh.py (`fresh.py ubuntu-24.04`): a distribution's official cloud
# image, a person with sudo, the bundle copied in, run-linux.sh run inside for the areas picked, its result copied
# out, the machine deleted.
#
#     simone-vm.sh <distro> <run> <areas, comma-separated> [--keep]
#
# Its own steps (the image, the machine made, its address, SSH, cloud-init, the bundle in, the results out, the
# machine removed) are the machine's: each is a line of results/steps.txt with the area `machine` (steps.sh's
# format), in the order they ran around the steps run-linux.sh wrote inside (those before it first, those after it
# last: fresh.py tells the set-up from the end by that), and a failed one ends the run here: fresh.py reads it as a
# machine fault. Runs as Michel's account through libvirt (the libvirt group: no sudo). It only ever makes, stops and
# deletes what it names hiro-fresh-*: never another machine (Home Assistant's haos) or volume. One machine per call,
# 2 CPUs and 4 GB, on libvirt's NAT network (default): the house's LAN never sees it. Machines run side by side there:
# each core announces a name of its own (HIRO_FRESH_NAME, its row's in machines.py).
set -euo pipefail
DISTRO="$1"
RUN="$2"
AREAS="$3"
KEEP="${4:-}"
ROOT="$HOME/hiro-fresh"
HERE="$ROOT/runs/$RUN"
VM="hiro-fresh-$RUN"
BASE="hiro-fresh-base-$DISTRO"
POOL=images
CONN=qemu:///system
MEMORY_MB=4096
CPUS=2
DISK_GB=40
RUN_S=$((3 * 3600))  # the run inside: each of its steps has its own limit; past this the machine is the fault
NAME="${HIRO_FRESH_NAME:?fresh.py names the core: machines.py}"  # the core's name inside, the machine's own
# A machine that is gone (forced off) is noticed within a minute, never waited on until TCP gives up
SSH_OPTS=(-i "$HERE/key" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=5
          -o ServerAliveInterval=15 -o ServerAliveCountMax=4)
STEPS="$HERE/machine-steps.txt"  # until the results are out; then results/steps.txt, the machine's steps first
END_STEPS="$HERE/machine-end.txt"  # its own steps after the run inside, until the results are out: they go last
MSTAGE=setup  # where its own steps sit in the machine's flow: before the run inside (setup), then after it (end)
IP=""

say() { printf '[simone] %s\n' "$*"; }
v() { virsh -q -c "$CONN" "$@"; }

[[ "$VM" == hiro-fresh-* ]] || { echo "refusing a machine not named hiro-fresh-*: $VM" >&2; exit 2; }

record() {  # area name ok seconds detail
  local to="$STEPS"
  [ "$MSTAGE" = end ] && [ "$STEPS" = "$HERE/machine-steps.txt" ] && to="$END_STEPS"
  printf '%s|%s|%s|%s|%s|\n' "$1" "$2" "$3" "$4" "${5//|//}" >>"$to"
  # Its end for the lab's live events (steps.sh's line), saying where it sits: before the run inside, or after
  printf '##lab|end|%s||%s|%s|%s|%s\n' "$MSTAGE" "${2//|//}" "$3" "$4" "${5//|//}"
}

# mstep <name> <command...>: one of the machine's own steps, timed (each command bounds its own time); its failure
# ends the run here, a machine fault
mstep() {
  local name="$1"; shift
  local start=$SECONDS code=0
  printf '##lab|start|%s||%s\n' "$MSTAGE" "${name//|//}"
  WHY=""  # a step's own words for its failure, when it has better ones than its exit code
  "$@" || code=$?
  local took=$((SECONDS - start))
  if [ $code -eq 0 ]; then
    record machine "$name" yes "$took" "as expected"
    say "PASS $name"
    return 0
  fi
  local detail="${WHY:-exit $code}"
  [ $code -eq 124 ] && detail="ended at its time limit"
  record machine "$name" no "$took" "$detail"
  say "FAIL $name: $detail (a machine fault: the run stops here)"
  exit 1
}

# The run's steps in order, in results/steps.txt: the machine's own before the run inside, those run-linux.sh wrote
# inside, then its own after it
merge() {
  [ "$STEPS" = "$HERE/machine-steps.txt" ] || return 0
  mkdir -p "$HERE/results"
  { cat "$STEPS"; cat "$HERE/results/steps.txt" 2>/dev/null || true; cat "$END_STEPS" 2>/dev/null || true; } \
    >"$HERE/steps.tmp"
  mv "$HERE/steps.tmp" "$HERE/results/steps.txt"
  STEPS="$HERE/results/steps.txt"
}

image_url() {
  case "$1" in
    ubuntu-24.04) echo https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img ;;
    debian-13) echo https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-amd64.qcow2 ;;
    *) echo "unknown distribution: $1 (ubuntu-24.04, debian-13)" >&2; return 1 ;;
  esac
}

cleanup() {
  MSTAGE=end  # the machine removed is its end, even after a set-up step failed
  merge
  if [ "$KEEP" = --keep ]; then
    say "Kept: $VM at ${IP:-?} (ssh ${SSH_OPTS[*]} person@${IP:-?}); remove it: virsh destroy $VM; virsh undefine $VM --nvram; virsh vol-delete $VM.qcow2 --pool $POOL; virsh vol-delete $VM-seed.iso --pool $POOL"
    return
  fi
  v destroy "$VM" >/dev/null 2>&1 || true
  v undefine "$VM" --nvram >/dev/null 2>&1 || true  # its UEFI variables with it
  v vol-delete "$VM.qcow2" --pool "$POOL" >/dev/null 2>&1 || true
  v vol-delete "$VM-seed.iso" --pool "$POOL" >/dev/null 2>&1 || true
  rm -f "$HERE/key" "$HERE/key.pub" "$HERE/bundle.tar"
  if v dominfo "$VM" >/dev/null 2>&1; then
    record machine "the machine removed" no 0 "$VM is still defined"
    say "FAIL the machine removed: $VM is still defined"
  else
    record machine "the machine removed" yes 0 "as expected"
    say "Removed $VM"
  fi
}

# The steps' functions run under mstep's `||`, where bash ignores set -e: each command that can fail returns itself.

# The distribution's image, once: downloaded, then a libvirt volume each run's disk starts from
base_image() {
  v vol-info "$BASE" --pool "$POOL" >/dev/null 2>&1 && return 0
  mkdir -p "$ROOT/images" || return 1
  local url
  url="$(image_url "$DISTRO")" || return 1
  say "First run of $DISTRO: downloading $url"
  timeout 1800 curl -fL --retry 3 -o "$ROOT/images/$DISTRO.part" "$url" || return 1
  mv "$ROOT/images/$DISTRO.part" "$ROOT/images/$DISTRO.qcow2" || return 1
  v vol-create-as "$POOL" "$BASE" "$(stat -c%s "$ROOT/images/$DISTRO.qcow2")" --format raw >/dev/null || return 1
  v vol-upload "$BASE" "$ROOT/images/$DISTRO.qcow2" --pool "$POOL" || return 1
  v pool-refresh "$POOL" >/dev/null || return 1  # libvirt reads the image's own format (qcow2)
  rm -f "$ROOT/images/$DISTRO.qcow2"
}

# The person (sudo without a password: the only shortcut, as in WSL), this run's own key, and the machine started
make_machine() {
  ssh-keygen -q -t ed25519 -N "" -C "$VM" -f "$HERE/key" || return 1
  mkdir -p "$HERE/seed" || return 1
  cat >"$HERE/seed/user-data" <<EOF
#cloud-config
users:
  - name: person
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    shell: /bin/bash
    ssh_authorized_keys:
      - $(cat "$HERE/key.pub")
EOF
  # The machine's own name (avahi announces it too), never the core's: two machines differ in both
  printf 'instance-id: %s\nlocal-hostname: %s\n' "$VM" "${DISTRO//./-}" >"$HERE/seed/meta-data"
  xorriso -as mkisofs -quiet -o "$HERE/seed.iso" -V cidata -J -r "$HERE/seed/user-data" "$HERE/seed/meta-data" || return 1
  v vol-create-as "$POOL" "$VM-seed.iso" "$(stat -c%s "$HERE/seed.iso")" --format raw >/dev/null || return 1
  v vol-upload "$VM-seed.iso" "$HERE/seed.iso" --pool "$POOL" || return 1
  v vol-create-as "$POOL" "$VM.qcow2" "${DISK_GB}G" --format qcow2 --backing-vol "$BASE" --backing-vol-format qcow2 >/dev/null \
    || return 1
  say "Starting $VM ($DISTRO, $CPUS CPUs, $((MEMORY_MB / 1024)) GB, UEFI, libvirt's NAT network)"
  # UEFI, as a machine bought today boots: Debian 13's cloud image restarts as its kernel starts under libvirt's
  # default BIOS (a loop at GRUB's "Booting", Nov 28, 2026) and boots under UEFI; Ubuntu's boots under both. The seed
  # is a read-only virtio disk: under UEFI neither image reads it as an IDE CD-ROM, so cloud-init never set the network
  # up.
  timeout 300 virt-install -q --connect "$CONN" --name "$VM" --memory "$MEMORY_MB" --vcpus "$CPUS" --boot uefi \
    --disk "vol=$POOL/$VM.qcow2,bus=virtio" --disk "vol=$POOL/$VM-seed.iso,device=disk,bus=virtio,readonly=on" \
    --import --osinfo detect=on,require=off --network network=default,model=virtio \
    --graphics none --noautoconsole
}

got_address() {  # within 5 min
  for _ in $(seq 1 60); do
    IP="$(v domifaddr "$VM" --source lease 2>/dev/null | awk '/ipv4/ {sub("/.*", "", $4); print $4; exit}')"
    [ -n "$IP" ] && { say "$VM is at $IP"; return 0; }
    sleep 5
  done
  say "$VM got no address in 5 min"
  return 1
}

answers_ssh() {  # within 5 min
  for _ in $(seq 1 60); do ssh "${SSH_OPTS[@]}" "person@$IP" true 2>/dev/null && return 0; sleep 5; done
  return 1
}

booted() {
  local up
  up="$(timeout 600 ssh "${SSH_OPTS[@]}" "person@$IP" 'cloud-init status --wait >/dev/null; . /etc/os-release; echo "up: $PRETTY_NAME"')" \
    || return 1
  say "$up"
}

bundle_in() {
  timeout 900 scp "${SSH_OPTS[@]}" -q "$HERE/bundle.tar" "person@$IP:bundle.tar" &&
    timeout 300 ssh "${SSH_OPTS[@]}" "person@$IP" 'mkdir -p hiro-test && tar -xf bundle.tar -C hiro-test && rm bundle.tar'
}

results_out() {
  timeout 600 scp "${SSH_OPTS[@]}" -q -r "person@$IP:results" "$HERE/"
}

reachable() {  # ssh's exit code of the run inside: 255 is ssh's own, the connection lost, not the run script's
  [ "$1" -ne 255 ] && return 0
  WHY="the machine stopped answering during its run (ssh exit 255)"
  return 1
}

: >"$STEPS"
: >"$END_STEPS"
trap cleanup EXIT
trap 'exit 143' TERM  # fresh.py's time limit for the whole machine: the cleanup above still runs

mstep "the distribution's image" base_image
mstep "the machine made and started" make_machine
mstep "got an address" got_address
mstep "answers SSH" answers_ssh
mstep "booted (cloud-init done)" booted
mstep "the bundle copied in" bundle_in

say "The run inside (its output below)"
# Its end is the machine's question: a machine that went away mid-run leaves no `finished`, and fresh.py says so
inside=0
timeout -k 60 "$RUN_S" ssh "${SSH_OPTS[@]}" "person@$IP" \
  "HIRO_FRESH_NAME='$NAME' bash hiro-test/run-linux.sh \$HOME/hiro-test \$HOME/results '$AREAS'" </dev/null || inside=$?
MSTAGE=end
mstep "stayed reachable through its run" reachable "$inside"
mstep "the results copied out" results_out
merge

# Another machine asks for the name: Simone itself, on the NAT network the machine announces on (the install area's)
if [[ ",$AREAS," == *,install,* ]] && [ -f "$HERE/results/finished" ] && grep -q '^install|' "$HERE/results/steps.txt"; then
  if host="$(timeout 30 avahi-resolve -4 -n "$NAME.local" 2>&1)" && [ -n "$host" ]; then ok=yes; else ok=no; fi
  printf '$ avahi-resolve -4 -n %s.local   (on Simone)\n%s\n' "$NAME" "$host" >"$HERE/results/logs/99-another-machine-resolves.log"
  printf 'install|Simone resolves %s.local|%s|0|%s|logs/99-another-machine-resolves.log\n' "$NAME" "$ok" \
    "$([ $ok = yes ] && echo 'as expected' || echo 'see its log')" >>"$STEPS"
  printf '%s %-34s %s\n' "$([ $ok = yes ] && echo PASS || echo FAIL)" "Simone resolves $NAME.local" "$host"
fi
