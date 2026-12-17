#!/usr/bin/env bash
# Start throwaway Firestore and Storage emulators (firebase-tools and their JARs, from the image) for a stage that runs
# the test suite, on the job container's loopback (127.0.0.1:8180 and :9199).
# Sandboxed Bash reaches the ports through with-test-services, which forwards them over the sandbox's HTTP proxy
# (the sandbox blocks Unix sockets and has a loopback of its own).
# Run as root before the agent starts (copied out of the workspace first, like every check), from the job's workspace.
# Prints the settings, for the project's env file (agent_job.sh services): the emulators' hosts and project id.
#
# The emulators run outside the sandbox with open network access, and their admin API shares the data ports: a request
# to 8180 can make the Firestore emulator write an export wherever the caller names, and one to 9199 does the same for
# Storage, so agent code in the sandbox can ask for a file write by a process outside it. What holds is where the
# emulators can write and what they can read, not a filter on the requests (an h2c request on the same port can't be
# told from gRPC without parsing HTTP/2). They run as their own user, inside a bubblewrap view of the filesystem that is
# read-only but for that user's home, with the runner's directories and the workspace hidden, from a configuration
# this script generates (never the checkout's firebase.json, whose UI is on and which names deploy hooks), with rules
# files copied now into a root-owned directory (firebase-tools re-reads the files it is given when they change, so a
# file in the workspace could be swapped for a symlink to anything the user can read), and with the image's
# firebase-tools (never a copy in the workspace, which the agent can rewrite). When bubblewrap can't run as that user
# the script fails: the view is the control. The script checks all of this before it returns. The data is disposable:
# gone with the container. Agent code can still stop the emulators (POST /shutdown on 8180) or crash one; nothing
# restarts them in the run, and verify says so.
# The ports are fixed, as the checks and the project's tests name them: the project's firebase.json must agree.
# Usage: test-services.sh <socket-dir> <database> <firebase-dir>
#   <socket-dir>    accepted and unused: agent_job.sh passes the same first two arguments to every profile
#   <database>      the emulators' project id: demo-<name>, which firebase-tools treats as offline
#   <firebase-dir>  the directory below the workspace that holds firebase.json (factory.json's stack.python)
set -euo pipefail

: "${1:?test-services: no socket directory argument}"
db=$2 fdir=$3
fail() { echo "test-services: $1" >&2; exit 1; }
[[ $db =~ ^demo-[a-z0-9-]{1,20}$ ]] || fail "bad project id $db: it must be demo- and 1 to 20 of a-z, 0-9 and -"
[[ $fdir =~ ^[A-Za-z0-9._/-]+$ ]] && [[ /$fdir/ != */../* ]] && [ "${fdir:0:1}" != / ] \
  || fail "the firebase directory must be a plain relative path below the workspace: got $fdir"
ws=$(cd "${GITHUB_WORKSPACE:?test-services: GITHUB_WORKSPACE is not set}" && pwd -P)
src=$ws/$fdir/firebase.json
[ -f "$src" ] || fail "no firebase.json in $ws/$fdir"

user=firebase-emu uid=1500
home=/var/lib/firebase-emu
conf=/var/lib/factory-emulators
jars=${FIREBASE_EMULATORS_PATH:-/opt/firebase-emulators}
fs_port=8180 st_port=9199
private=127.0.0.2
log=$conf/emulators.log

# The rules files firebase.json names: only these two strings are taken from the checkout's file (the generated
# configuration sets everything else), and each file is copied, below.
rules() {
  local rel
  rel=$(jq -er --arg s "$1" '.[$s].rules | if type == "string" then . else error("not a string") end' "$src" 2> /dev/null) \
    || fail "firebase.json's $1.rules isn't a single string (several databases or targets aren't supported)"
  [[ $rel =~ ^[A-Za-z0-9._/-]+$ ]] && [ "${rel:0:1}" != / ] && [[ /$rel/ != */../* ]] \
    || fail "firebase.json's $1.rules must be a plain relative path: got $rel"
  [ -f "$ws/$fdir/$rel" ] || fail "firebase.json's $1.rules names $rel, which isn't a file"
  realpath "$ws/$fdir/$rel"
}
fr=$(rules firestore)
sr=$(rules storage)
for r in "$fr" "$sr"; do
  case $r in "$ws"/*) ;; *) fail "a rules file resolves outside the workspace: $r" ;; esac
done
jq -e --argjson f "$fs_port" --argjson s "$st_port" \
  '[.emulators.firestore.port, .emulators.storage.port] == [$f, $s] and ([.emulators.firestore.port, .emulators.storage.port] | map(type == "number" and . == floor) | all)' "$src" > /dev/null 2>&1 \
  || fail "firebase.json must set emulators.firestore.port to $fs_port and emulators.storage.port to $st_port: the profile's checks and the project's tests use them"
for jar in cloud-firestore-emulator cloud-storage-rules-runtime; do
  ls "$jars/$jar"-v*.jar > /dev/null 2>&1 || fail "the image has no $jar JAR in $jars: rebuild it"
done

# From here on something may be running: a failed check kills everything of the emulators' user (and so the bridges).
finished=no
cleanup() { [ "$finished" = yes ] || [ "$(id -u)" != 0 ] || pkill -9 -u "$uid" 2> /dev/null || true; }
trap cleanup EXIT

install -d -m 755 "$conf"
install -m 644 "$fr" "$conf/firestore.rules"
install -m 644 "$sr" "$conf/storage.rules"
jq -n --arg fr "$conf/firestore.rules" --arg sr "$conf/storage.rules" --arg ip "$private" --argjson f "$fs_port" --argjson s "$st_port" \
  '{firestore: {rules: $fr}, storage: {rules: $sr},
    emulators: {singleProjectMode: false, ui: {enabled: false},
                hub: {host: $ip, port: 4400}, logging: {host: $ip, port: 4500},
                firestore: {host: $ip, port: $f, websocketPort: 9150}, storage: {host: $ip, port: $s}}}' > "$conf/firebase.json"
chmod 644 "$conf/firebase.json"
# The emulators' home: their cache, config and logs (firebase-tools writes firebase-debug.log in its working directory).
install -d -m 700 -o "$user" -g "$user" "$home" "$home/tmp"

# What the emulators see: the image read-only, a private /tmp and /dev, the runner's directories and the workspace
# hidden under empty tmpfs mounts (one per top-level directory: a nested mount point would show inside its parent), and
# the emulators' home the only place they can write.
cands=(/__w /github /__e "${RUNNER_TEMP:-}" "${CHECKS:-}" "$ws")
norm=()
for d in "${cands[@]}"; do
  if [ -n "$d" ] && [ -d "$d" ]; then norm+=("$(realpath "$d")"); fi
done
hidden=()
for i in "${!norm[@]}"; do
  d=${norm[$i]}
  [ "$d" != / ] || fail "refusing to hide /"
  covered=no
  for j in "${!norm[@]}"; do
    e=${norm[$j]}
    # Under another entry, or the same entry listed earlier.
    if [ "$i" != "$j" ] && { [[ $d == "$e"/* ]] || { [ "$d" = "$e" ] && [ "$j" -lt "$i" ]; }; }; then covered=yes; fi
  done
  [ "$covered" = no ] && hidden+=("$d")
done
view=(--die-with-parent --unshare-pid --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --bind "$home" "$home")
for d in "${hidden[@]}"; do view+=(--tmpfs "$d"); done
bwrap_err=$(runuser -u "$user" -- bwrap "${view[@]}" -- true 2>&1) \
  || fail "bwrap can't run as $user (${bwrap_err%%$'\n'*}): the emulators' view is required. Every factory job container that starts services needs --security-opt seccomp=/etc/factory-runner/seccomp-bwrap.json --security-opt systempaths=unconfined (host/setup.sh installs the profile); if the Bash sandbox works on this runner, check the per-uid user-namespace policy for uid $uid"
echo "test-services: emulator confinement: bwrap as $user" >&2
confine=(runuser -u "$user" -- bwrap "${view[@]}" --)
# Each process gets only these variables; env -i is outermost, so they pass through the confinement unchanged.
launch=(env -i PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 "HOME=$home" "TMPDIR=$home/tmp"
        "FIREBASE_EMULATORS_PATH=$jars" JAVA_TOOL_OPTIONS=-Xmx1g NO_UPDATE_NOTIFIER=1 "${confine[@]}")

: > "$log"
chmod 644 "$log"
# The redirections go on the whole subshell: one that kept the step's output open would hold the step up after this
# script exits. The subshell stays (the trailing true keeps bash from exec'ing into the command): bwrap's
# --die-with-parent is tied to its parent, which must outlive this script.
(cd "$home"; setsid "${launch[@]}" firebase emulators:start --config "$conf/firebase.json" --project "$db" \
   --only firestore,storage; true) > "$log" 2>&1 < /dev/null &
# The public bridge: only these two ports are on 127.0.0.1, which the sandbox reaches as localhost. The hub, logging and
# websocket ports are on $private. nodelay on both legs: without it a suite of many small sequential requests runs
# about six times slower (measured: 197 s against 34 s) and times out.
bridge() {
  (cd / && exec setsid env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin runuser -u "$user" -- socat \
     "TCP-LISTEN:$1,bind=127.0.0.1,fork,reuseaddr,nodelay" "TCP:$private:$1,nodelay") > /dev/null 2>&1 < /dev/null &
}
bridge "$fs_port"
bridge "$st_port"

http() { curl --noproxy '*' -s -m 3 -o /dev/null -w '%{http_code}' "$1" 2> /dev/null || true; }
for _ in $(seq 120); do
  [ "$(http "http://127.0.0.1:$fs_port/")" = 200 ] && [ "$(http "http://127.0.0.1:$st_port/")" != 000 ] && break
  sleep 0.5
done
[ "$(http "http://127.0.0.1:$fs_port/")" = 200 ] && [ "$(http "http://127.0.0.1:$st_port/")" != 000 ] \
  || { tail -n 30 "$log" >&2; fail "the emulators did not answer on 127.0.0.1:$fs_port and :$st_port within 60 s"; }
# The Firestore emulator runs on the copied rules file, not the checkout's: its command line says so (the Storage rules
# runtime is a second java process, which takes no rules argument).
pids=$(pgrep -u "$uid" -x java) || fail "no java process of uid $uid"
rules_ok=no
for pid in $pids; do
  cmd=$(tr '\0' '\n' < "/proc/$pid/cmdline" 2> /dev/null) || continue
  [[ $cmd == *cloud-firestore-emulator* ]] || continue
  [[ $'\n'"$cmd"$'\n' == *$'\n'--rules$'\n'"$conf/firestore.rules"$'\n'* ]] && rules_ok=yes
done
[ "$rules_ok" = yes ] || fail "the Firestore emulator's command line doesn't name $conf/firestore.rules after --rules"

# A listener's address, from ss's local address and port. ss writes an IPv6 socket's IPv4-mapped address as
# [::ffff:a.b.c.d], and that socket takes IPv4 connections to a.b.c.d, so it is read as a.b.c.d. A JVM's listeners are
# such sockets wherever the container has IPv6 (Docker leaves it off by default, so a local run can show only IPv4).
listen_addr() {
  local a=${1%:*}
  a=${a#\[}
  a=${a%\]}
  printf '%s\n' "${a#::ffff:}"
}
# The emulators' user's listeners, as `ss -H -ltnpe` rows on stdin.
check_emulator_listeners() {
  local laddr rest addr port seen_fs=no seen_st=no counted=0
  while read -r _ _ _ laddr _ rest; do
    [[ $rest =~ (^|[[:space:]])uid:$uid([[:space:]]|$) ]] || continue
    counted=$((counted + 1))
    addr=$(listen_addr "$laddr") port=${laddr##*:}
    case $addr in
      "$private") ;;
      127.0.0.1)
        if [ "$port" = "$fs_port" ] && [[ $rest == *'"socat"'* ]]; then seen_fs=yes
        elif [ "$port" = "$st_port" ] && [[ $rest == *'"socat"'* ]]; then seen_st=yes
        else fail "the emulators' user listens on 127.0.0.1:$port, reachable from the sandbox"; fi ;;
      *) fail "the emulators' user listens on $laddr, not on loopback only" ;;
    esac
  done
  [ "$counted" -gt 0 ] || fail "ss listed no listener of uid $uid"
  [ "$seen_fs" = yes ] && [ "$seen_st" = yes ] || fail "the bridged ports $fs_port and $st_port were not both seen listening"
}
# Port $1's listeners, of any user, as `ss -H -ltn` rows on stdin: only the emulators' own, on $private. A list of
# allowed addresses, not refused ones, since 127.0.0.1, every address, ::1 and scoped forms such as 127.0.0.1%lo can
# all be reachable from the sandbox.
check_port_private() {
  local laddr
  while read -r _ _ _ laddr _; do
    [ -n "$laddr" ] || continue
    [ "$(listen_addr "$laddr")" = "$private" ] || fail "port $1 listens on $laddr, not on $private only"
  done
}
# Fail closed if the confinement didn't take.
# Every listening socket of the emulators' user (ss run as that user, which is the one that can name the processes):
# on 127.0.0.1 only the two bridged ports (socat's), everything else on $private. The sandbox's proxy allows CONNECT to
# `localhost` on any port, which is 127.0.0.1, so a listener there would be reachable from the sandbox; the Firestore
# emulator's ephemeral JVM ports follow its host setting, and measured on $private, not on 127.0.0.1.
rows=$(runuser -u "$user" -- ss -H -ltnpe 2> /dev/null) || fail "ss failed: the emulators' listeners can't be checked"
check_emulator_listeners <<< "$rows"
for port in 4000 4400 4500 9150; do
  out=$(ss -H -ltn "sport = :$port") || fail "ss failed: port $port can't be checked"
  check_port_private "$port" <<< "$out"
done
# The emulators' processes run as that user and hold only the variables they were given (started under env -i). The
# oldest of each is the parent; each environment is read as that user.
for name in java node socat; do
  pid=$(pgrep -o -u "$uid" -x "$name") || fail "no $name process of uid $uid"
  env_vars=$(runuser -u "$user" -- cat "/proc/$pid/environ" 2> /dev/null | tr '\0' '\n') || true
  printf '%s\n' "$env_vars" | grep -q '^PATH=' || fail "can't read the environment of the $name process $pid"
  if printf '%s\n' "$env_vars" | grep -vE '^(PATH|LANG|HOME|TMPDIR|FIREBASE_EMULATORS_PATH|JAVA_TOOL_OPTIONS|NO_UPDATE_NOTIFIER|IS_FIREBASE_CLI|USER|LOGNAME|SHELL|PWD|SHLVL|_|OLDPWD)=|^$' > /dev/null; then
    fail "the $name server holds variables it was not given"
  fi
done
# The view, from inside: nothing writable but the emulators' home (and the view's own private /tmp and /dev/shm), and
# nothing of the runner or the workspace to see. Each call has to prove it ran: a marker the command prints after it, so
# a bubblewrap that failed to start can't read as "refused" or "empty".
inside() { env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin "${confine[@]}" bash -c "$1" 2> /dev/null || true; }
[ "$(inside "touch '$home/tmp/probe' && rm '$home/tmp/probe' && echo wrote")" = wrote ] \
  || fail "the emulators' user can't write its own scratch directory"
for target in /opt/factory-probe /var/tmp/factory-probe /etc/factory-probe /usr/local/factory-probe; do
  out=$(inside "touch '$target' 2> /dev/null; echo rc=\$?")
  [[ $out =~ ^rc=[1-9] ]] || fail "the emulators' user can write $target (or the view didn't run: $out)"
done
for d in "${hidden[@]}" /tmp; do
  [ "$(inside "ls -A '$d' && echo __end")" = __end ] || fail "the emulators' view of $d isn't empty (or the view didn't run)"
done
# The export endpoint writes what the emulators' user can write. A positive control first (into the user's own scratch
# directory: 200, with files), then directories that exist outside the view and are world-writable: each must refuse and
# stay empty. Firestore only: a Storage export to a path it can't write crashes the emulators.
export_to() {
  curl --noproxy '*' -s -m 10 -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    "http://127.0.0.1:$fs_port/emulator/v1/projects/$db:export" \
    -d "{\"database\":\"projects/$db/databases/(default)\",\"export_directory\":\"$1\",\"export_name\":\"x\"}" || true
}
control=$home/tmp/export-control
install -d -m 700 -o "$user" -g "$user" "$control"
[ "$(export_to "$control")" = 200 ] && [ -n "$(ls -A "$control/x" 2> /dev/null)" ] \
  || fail "a Firestore export into the emulators' own scratch directory didn't write: the export check below would prove nothing"
rm -rf "$control"
for target in /tmp/factory-export-probe /var/tmp/factory-export-probe /dev/shm/factory-export-probe "$ws/factory-export-probe"; do
  install -d -m 777 "$target"
  code=$(export_to "$target")
  [ "$code" != 200 ] && [ -z "$(ls -A "$target")" ] || fail "a Firestore export wrote into $target"
  rmdir "$target"
done
[ "$(http "http://127.0.0.1:$fs_port/")" = 200 ] || fail "the emulators stopped during the checks"

finished=yes
cat <<ENV
FIRESTORE_EMULATOR_HOST=127.0.0.1:$fs_port
FIREBASE_STORAGE_EMULATOR_HOST=127.0.0.1:$st_port
STORAGE_EMULATOR_HOST=http://127.0.0.1:$st_port
GCLOUD_PROJECT=$db
ENV
