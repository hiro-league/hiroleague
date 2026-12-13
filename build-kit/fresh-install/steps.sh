#!/usr/bin/env bash
# The step contract inside a machine, in bash (a Linux machine, the Mac): sourced by run-linux.sh and run-mac.sh, and
# used by every area's script (areas/<area>/linux.sh, mac.sh). The same contract as steps.ps1 on Windows.
#
# Every step has a name, the result it expects and a time limit, and writes one line to $RESULTS/steps.txt:
#     area|step|ok|seconds|detail|log|group        ok: yes, no or skip
# The area is the one being run (`area install`), or `machine` for the machine's own steps (the probe): fresh.py
# reads a failed machine step as a machine fault and a failed area step as a product failure, by where it sits,
# never by its words (but for a download that timed out, uv's own words in the step's log: fresh.py reads that as the
# machine's). A step past its time limit is ended (its whole process group) and fails the same way. Inside an
# area the steps come in groups, for people (`group "Hello"`: the steps after it, until the next group or area).
# Each step also says its start and its end on the output, one line each, for the lab's live events (fresh.py reads
# and drops them):
#     ##lab|start|area|group|step        ##lab|end|area|group|step|ok|seconds|detail
#
#     step  <name> <expect: ok|fails> <pattern or ""> <limit s> <command...>   a step of the person's
#     check <name> <limit s> <command...>                                      a check, not a step of the person's
#     gate  <why>       the area's remaining steps are skipped, with why (a step they all need failed)
#     group <name>      the steps after it are in this group (for people; no effect on the outcome)
#
# A command may be a shell function, exported (`export -f`): each step runs in its own bash under the limit. It finds
# its own log's path in STEP_LOG, to leave files of its own beside it (the tests area's results: suites.py).
# Needs RESULTS set before it is sourced; nothing waits on a question: a step that asks fails.

STEPS_FILE="$RESULTS/steps.txt"
mkdir -p "$RESULTS/logs"
N=$(ls "$RESULTS/logs" | wc -l | tr -d ' ')  # the Mac's second part (after its restart) numbers on
AREA=machine
GROUP=""
SKIP_WHY=""

# The time limit: the command in a process group of its own, ended (TERM, then KILL 10 s later) at the limit, with
# exit 124. Perl, since a Mac has neither timeout nor setsid; it is on every machine (Debian's perl-base, macOS's own)
LIMITER='
my ($limit, @cmd) = @ARGV;
my $pid = fork;
die "fork: $!\n" unless defined $pid;
if ($pid == 0) { setpgrp(0, 0); exec { $cmd[0] } @cmd; die "exec $cmd[0]: $!\n"; }
setpgrp($pid, $pid);
my $ended = 0;
$SIG{ALRM} = sub { if ($ended++) { kill "KILL", -$pid } else { kill "TERM", -$pid; alarm 10 } };
alarm $limit;
my $r;
do { $r = waitpid($pid, 0) } until $r == $pid || ($r == -1 && !$!{EINTR});
my $status = $?;
alarm 0;
if ($ended) { kill "KILL", -$pid; exit 124 }
exit($status & 127 ? 128 + ($status & 127) : $status >> 8);
'

limited() {  # limit command...
  local limit="$1"; shift
  perl -e "$LIMITER" "$limit" bash -c '"$@"' bash "$@"
}

area() { AREA="$1"; GROUP=""; SKIP_WHY=""; }
group() { GROUP="${1//|//}"; }
gate() { SKIP_WHY="$1"; }

started() {  # name: the step's start, for the lab's live events
  printf '##lab|start|%s|%s|%s\n' "$AREA" "$GROUP" "${1//|//}"
}

record() {  # name ok seconds detail log
  printf '%s|%s|%s|%s|%s|%s|%s\n' "$AREA" "$1" "$2" "$3" "${4//|//}" "$5" "$GROUP" >>"$STEPS_FILE"
  printf '##lab|end|%s|%s|%s|%s|%s|%s\n' "$AREA" "$GROUP" "${1//|//}" "$2" "$3" "${4//|//}"
  local mark=PASS
  [ "$2" = no ] && mark=FAIL
  [ "$2" = skip ] && mark=SKIP
  printf '%s %-34s %s\n' "$mark" "$1" "$4"
}

new_log() {  # name: the step's log in LOG (set here, never in a subshell, so the count goes on)
  N=$((N + 1))
  local name="$1"
  LOG="$(printf '%s/logs/%02d-%s.log' "$RESULTS" "$N" "${name// /-}")"
}

# step <name> <expect: ok|fails> <pattern or ""> <limit s> <command...>: passes when its exit code is as expected and
# its output holds the pattern
step() {
  local name="$1" expect="$2" pattern="$3" limit="$4"; shift 4
  if [ -n "$SKIP_WHY" ]; then record "$name" skip 0 "$SKIP_WHY" ""; return 1; fi
  new_log "$name"
  local log="$LOG"
  local start=$SECONDS
  export STEP_LOG="$log"
  started "$name"
  { echo "\$ $*"; limited "$limit" "$@"; } </dev/null >"$log" 2>&1
  local code=$?
  local took=$((SECONDS - start)) ok=yes detail="exit $code"
  if [ "$expect" = ok ] && [ $code -ne 0 ]; then ok=no; fi
  if [ "$expect" = fails ] && [ $code -eq 0 ]; then ok=no; fi
  if [ -n "$pattern" ] && ! grep -qiE "$pattern" "$log"; then ok=no; detail="$detail, no \"$pattern\" in its output"; fi
  if [ $code -eq 124 ] && [ $took -ge $((limit - 1)) ]; then ok=no; detail="ended at its time limit ($limit s)"; fi
  record "$name" "$ok" "$took" "$detail" "logs/$(basename "$log")"
  [ "$ok" = yes ]
}

# check <name> <limit s> <command...>: passes when the command exits 0
check() {
  local name="$1" limit="$2"; shift 2
  if [ -n "$SKIP_WHY" ]; then record "$name" skip 0 "$SKIP_WHY" ""; return 1; fi
  new_log "$name"
  local log="$LOG"
  local start=$SECONDS
  export STEP_LOG="$log"
  started "$name"
  limited "$limit" "$@" </dev/null >"$log" 2>&1
  local code=$?
  local took=$((SECONDS - start)) ok=yes detail="as expected"
  [ $code -ne 0 ] && { ok=no; detail="see its log"; }
  if [ $code -eq 124 ] && [ $took -ge $((limit - 1)) ]; then detail="ended at its time limit ($limit s)"; fi
  record "$name" "$ok" "$took" "$detail" "logs/$(basename "$log")"
  [ "$ok" = yes ]
}

# --- the probe: the machine itself, before the product is tested (each a machine step) -----------------------------

# http_epoch <url>: the time a server says it is (its Date header), in seconds since the epoch
http_epoch() {
  local d
  d="$(curl -sI --max-time 20 "$1" | tr -d '\r' | awk 'tolower($1) == "date:" { sub(/^[^:]*: */, ""); print; exit }')"
  [ -n "$d" ] || { echo "no Date from $1"; return 1; }
  date -u -d "$d" +%s 2>/dev/null || date -u -j -f '%a, %d %b %Y %H:%M:%S GMT' "$d" +%s
}

clock_is_right() {  # within 2 minutes of a server's own time: TLS and `hiro logs problems --since` read the clock
  local url="$1" theirs ours
  theirs="$(http_epoch "$url")" || return 1
  ours="$(date -u +%s)"
  echo "this machine: $(date -u), $url: $theirs (off by $((ours - theirs)) s)"
  [ $((ours - theirs)) -le 120 ] && [ $((theirs - ours)) -le 120 ]
}

answers() {  # url: any HTTP answer at all (the Pythons' mirror answers 404 at its root)
  local code
  code="$(curl -s -o /dev/null --max-time 30 -w '%{http_code}' "$1")"
  echo "$1: HTTP $code"
  [ "$code" != 000 ]
}

cache_answers() { answers "$1" && answers "$2"; }  # index pythons

# Each step runs in a bash of its own: the functions a step names are exported to it (a Debian sh is dash, which
# reads no exported function, so a step names the function itself, never `sh -c "fn"`)
export -f http_epoch clock_is_right answers cache_answers

# probe <bundle>: the machine's own steps; false when one failed (the areas are then not run: a machine fault)
probe() {
  local bundle="$1" ok=0 index="" pythons="" page
  area machine
  check "the step runner (perl)" 20 sh -c 'command -v perl && perl -v | head -2' || ok=1
  if [ -f "$bundle/CACHE" ]; then
    read -r index pythons < <(tr -d '\r' <"$bundle/CACHE")
    # One package's page (pip's, 76 KB), which still goes through to PyPI. A fix: the index's root lists every PyPI
    # project (52 MB), which proxpi rebuilds from PyPI once its copy has expired, past the 30 s limit: the first try of
    # every run failed, and cost a whole machine reset
    page="${index%/}/pip/"
    check "the package cache answers" 60 cache_answers "$page" "$pythons" || ok=1
    check "the clock is right" 60 clock_is_right "$page" || ok=1
  else
    check "the clock is right" 60 clock_is_right "https://pypi.org/simple/" || ok=1
  fi
  check "reaches the internet" 60 answers "https://astral.sh/uv/install.sh" || ok=1  # uv itself comes from there
  return $ok
}
