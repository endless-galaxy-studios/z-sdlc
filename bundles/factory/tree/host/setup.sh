#!/usr/bin/env bash
# Factory runner host setup (z-sdlc's factory bundle, design rules D2 and D3).
#
# Creates an unprivileged runner user with rootless Docker, firewalls that user away from every
# host-local and LAN address (databases, caches, admin panels, ...), verifies the isolation from
# inside a container, then installs the GitHub Actions runner as a systemd service that cannot start
# without the firewall: one or more instances, each with its own directory and work folder, so jobs
# run in parallel. The runners register to the organization's runner group, so every project that
# group allows shares them.
#
# Three tiers (design rule D3, and Enablement step 10's CI tier), each its own user, firewall table,
# runners and label (factory.json's runners.strict, runners.planning and runners.ci):
#   TIER=strict    factory-runner: implement, execute, revise. No host or LAN access, except, if host.conf names
#                  one, the browser host's front-end ports on the one address STRICT_BROWSER_HOST names (D6).
#   TIER=planning  factory-planner: spec and plan. The same firewall, plus the open internet the stages
#                  need and, if host.conf names one, a database port: on this host's own addresses, or on
#                  the one address PLANNING_DB_HOST names.
#   TIER=ci        factory-ci: a project's own CI jobs that must run self-hosted (end-to-end suites that
#                  outgrow GitHub-hosted runners), pull requests included. Registered runners like the other
#                  tiers', each job in a fresh container its workflow names (`container:`, an image from a
#                  registry, with the job's CPU, memory, process and shared-memory caps as options). Besides
#                  strict's steps: the cpu, memory and pids controllers delegated to the user (so those caps
#                  hold), the host's GPUs checked when host.conf names them (CI_JOB_GPUS), and a job-started
#                  hook that empties the job's workspace, so each job starts clean.
#   TIER=general   factory-general: light jobs that mustn't wait behind long ones (no Bash, 45 minutes at most, no
#                  environment or services: replies and triage's agent). Strict's firewall with no opening, its own
#                  user, slice and rootless Docker, so its jobs never wait on strict's. Two kinds of runner, each with
#                  a label of its own so neither takes the other's jobs: GENERAL_REPLY_RUNNERS for replies
#                  (runners.general_replies), registered first, then GENERAL_RUNNERS for the rest (runners.general).
#                  Raising GENERAL_RUNNERS adds runners at the end; changing GENERAL_REPLY_RUNNERS would give a
#                  registered runner the other kind's label, which setup refuses (re-register that runner instead).
#
# One host can run several organizations' runners. The first keeps the plain names above; each other
# organization sets RUNNER_INSTANCE in its own host.conf (for example `acme`), and gets its own users
# (factory-runner-acme, factory-planner-acme), firewall tables, services and runners, isolated from the
# others' as from the host. Setup refuses to touch runners registered to another organization.
#
# This host's settings are host.conf beside this script, committed to the default branch (each has a default; see
# the file). Run as root, from a checkout of that repository:
#   sudo bash setup.sh                          (strict tier)
#   sudo TIER=planning bash setup.sh            (planning tier)
#   sudo TIER=ci bash setup.sh                  (CI tier)
#   sudo TIER=general bash setup.sh             (general tier)
#   bash setup.sh --print-settings              (show the resolved settings and stop)
# The first run for a tier (every tier, strict too) names it and the repository whose default branch sets it up:
#   sudo TIER=<strict|planning|ci|general> TIER_OWNER=<owner>/<repository> bash setup.sh
# The shared tiers (strict, planning) belong to a repository of their own that holds only the host's setup and
# settings, never to a project; the CI tier belongs to the project whose CI it runs (process/factory.md, Enablement
# step 8).
# Idempotent: safe to re-run. Runner registration happens only when a registration token file exists
# (default: <this dir>/reg-token, mode 600). One token registers every new instance (it stays valid for
# an hour); the file is deleted after use.
#
# BEFORE IT CHANGES ANYTHING, setup checks the checkout it runs from: its repository (its origin) is the one that owns
# the tier (/etc/factory-runner/tiers/<unit>), and its setup files (.github/factory/host/, factory.json, defaults.json)
# are its default branch's, fetched with the checkout's own remote just then, so a checkout that is behind or holds a
# local edit can't set the host up with settings other than the committed ones. git runs as the person who ran sudo,
# with their own access to the repository. One setup runs at a time on a host.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

TIERS_DIR=/etc/factory-runner/tiers

# The checkout's git, as the person who ran sudo: root has no access of its own to the repository, and git run as root
# would leave root-owned files in that person's checkout. Their SSH agent comes along when sudo kept it
# (sudo --preserve-env=SSH_AUTH_SOCK). Without sudo (--print-settings, or a root login), plain git.
checkout_git() {
  if [[ $EUID -eq 0 && -n ${SUDO_USER:-} && $SUDO_USER != root ]]; then
    sudo -u "$SUDO_USER" -H env ${SSH_AUTH_SOCK:+"SSH_AUTH_SOCK=$SSH_AUTH_SOCK"} git -C "$SCRIPT_DIR" "$@"
  else
    git -c safe.directory='*' -C "$SCRIPT_DIR" "$@"
  fi
}

# The checkout's repository, <owner>/<repository>, from its origin's URL; empty when that isn't a GitHub repository.
checkout_repo() {
  { checkout_git remote get-url origin 2> /dev/null || true; } \
    | sed -nE 's#^(https://github\.com/|git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9-]+/[A-Za-z0-9._-]+)$#\2#p' \
    | sed -E 's#\.git$##'
}

# The checkout's setup files must be its default branch's, as the checkout's own remote has them now: a checkout that is
# behind, or holds an uncommitted edit, would set the host up with settings nobody reviewed.
check_current() {
  local branch
  branch=$({ checkout_git ls-remote --symref origin HEAD 2> /dev/null || true; } \
    | sed -nE 's#^ref: refs/heads/([^[:space:]]+)[[:space:]]+HEAD$#\1#p')
  [[ -n $branch ]] \
    || die "couldn't read the default branch of this checkout's origin as ${SUDO_USER:-root} (git ls-remote origin HEAD): make git fetch work for ${SUDO_USER:-root} in this checkout (with an SSH agent, run sudo --preserve-env=SSH_AUTH_SOCK), then run setup again"
  checkout_git fetch --quiet --no-tags origin "refs/heads/$branch" || die "couldn't fetch origin's $branch (above)"
  SETUP_TIP=$(checkout_git rev-parse --verify 'FETCH_HEAD^{commit}') || die "couldn't read the $branch just fetched"
  checkout_git diff --quiet "$SETUP_TIP" -- ':/.github/factory/host' ':/.github/factory/factory.json' \
      ':/.github/factory/defaults.json' \
    || die "this checkout's setup files aren't origin's $branch (${SETUP_TIP:0:7}): it's behind, or holds a local change (git diff origin/$branch -- .github/factory). Pull, or commit the change to $branch first, then run setup again"
}

# Only --print-settings reads other settings files: as root, setup reads the checkout's, the ones it checks.
overridden=${FACTORY_JSON:-}${DEFAULTS_JSON:-}${HOST_CONF:-}
FACTORY_JSON=${FACTORY_JSON:-$SCRIPT_DIR/../factory.json}
DEFAULTS_JSON=${DEFAULTS_JSON:-$SCRIPT_DIR/../defaults.json}
HOST_CONF=${HOST_CONF:-$SCRIPT_DIR/host.conf}
TOKEN_FILE=${TOKEN_FILE-$SCRIPT_DIR/reg-token}
# The tier and its owner are the operator's, on the command line: a claim must name its tier, so whether it did is
# taken before host.conf is read, and a host.conf that sets either is refused.
tier_named=${TIER:+yes} env_tier=${TIER-} env_owner=${TIER_OWNER-}
# host.conf is the default branch's (code-owned), like this script: setup checks that before it changes anything.
if [[ -f $HOST_CONF ]]; then
  # shellcheck source=/dev/null
  source "$HOST_CONF"
fi
# Refused for any assignment it makes, even one equal to the command line's, and for any change of value.
if { [[ -f $HOST_CONF ]] && grep -Eq '^[[:space:]]*(export[[:space:]]+|declare[[:space:]]+[^=]*)?(TIER|TIER_OWNER)=' "$HOST_CONF"; } \
    || [[ ${TIER-} != "$env_tier" || ${TIER_OWNER-} != "$env_owner" ]]; then
  printf 'ERROR: %s sets TIER or TIER_OWNER: they belong on the command line (sudo TIER=... bash setup.sh)\n' "$HOST_CONF" >&2
  exit 1
fi
# The settings: factory.json over the bundle's defaults.json, merged key by key as settings.py merges them. A host
# repository copies defaults.json with host/; a tip from before it has none, and setup reads factory.json alone.
SETTINGS_PY='import json, os, sys
def merge(base, over):
    if not isinstance(base, dict) or not isinstance(over, dict):
        return over
    return {**base, **{k: merge(base[k], v) if k in base else v for k, v in over.items()}}
values = merge(json.load(open(sys.argv[2])) if os.path.isfile(sys.argv[2]) else {}, json.load(open(sys.argv[1])))'
setting() { python3 -I -c "$SETTINGS_PY"'
v = values
for k in sys.argv[3].split("."):
    v = v[k]
print(v)' "$FACTORY_JSON" "$DEFAULTS_JSON" "$1"; }
# The repository's owner: the checkout's origin's.
origin_owner() {
  checkout_repo | sed -E 's#/.*##'
}

FACTORY_ORG=${FACTORY_ORG:-$(origin_owner)}
# A tier's runner group: factory.json's runners.groups.<shared|ci>, as bootstrap.py reads it.
group_setting() { python3 -I -c "$SETTINGS_PY"'
r = values.get("runners") or {}
print((r.get("groups") or {}).get(sys.argv[3]) or sys.argv[4])' "$FACTORY_JSON" "$DEFAULTS_JSON" "$1" "$2"; }
RUNNER_HOME_BASE=${RUNNER_HOME_BASE:-/var/lib/factory}
RUNNER_NAME_PREFIX=${RUNNER_NAME_PREFIX:-$(hostname -s)}
LAN_DNS=${LAN_DNS:-}
PROBE_PORTS=${PROBE_PORTS:-22 80 443 3000 5432 6379 8000 8080}
PLANNING_DB_PORT=${PLANNING_DB_PORT:-}
PLANNING_DB_HOST=${PLANNING_DB_HOST:-}
RUNNER_INSTANCE=${RUNNER_INSTANCE:-}
if [[ -n $RUNNER_INSTANCE && ! $RUNNER_INSTANCE =~ ^[a-z][a-z0-9]{0,11}$ ]]; then
  printf 'ERROR: RUNNER_INSTANCE must be a lowercase letter then up to 11 lowercase letters or digits\n' >&2; exit 1
fi
# Names for this organization's runners: plain for the host's first organization, suffixed for another.
dash=${RUNNER_INSTANCE:+-$RUNNER_INSTANCE} under=${RUNNER_INSTANCE:+_$RUNNER_INSTANCE}

TIER=${TIER:-strict}
DB_HOST=
BROWSER_HOST= BROWSER_PORTS=
case $TIER in
  strict)
    RUNNER_USER=factory-runner$dash
    NFT_TABLE=factory_runner$under; NFT_FILE=/etc/factory-runner/firewall$dash.nft; FW_UNIT=factory-firewall$dash
    RUNNER_UNIT=factory-runner$dash; RUNNER_LABELS=$(setting runners.strict); NAME_PREFIX=$RUNNER_NAME_PREFIX-factory
    DEFAULT_COUNT=${STRICT_RUNNERS:-3}; MEM_HIGH=${STRICT_MEMORY_HIGH:-8G}; MEM_MAX=${STRICT_MEMORY_MAX:-10G}
    CPU_QUOTA=${STRICT_CPU_QUOTA:-400%}
    RUNNER_GROUP=$(group_setting shared factory-pool)
    # The strict tier's one exception (D6): the browser host's front ends, one port per Playwright version, on
    # the one address STRICT_BROWSER_HOST names. The stages' sandbox narrows it to the project's own version.
    BROWSER_HOST=${STRICT_BROWSER_HOST:-}
    if [[ -n $BROWSER_HOST ]]; then BROWSER_PORTS=${STRICT_BROWSER_PORTS:-3100-3199}; fi
    DB_PORT= ;;
  planning)
    RUNNER_USER=factory-planner$dash
    NFT_TABLE=factory_planner$under; NFT_FILE=/etc/factory-runner/planner-firewall$dash.nft
    FW_UNIT=factory-planner-firewall$dash
    RUNNER_UNIT=factory-planner$dash; RUNNER_LABELS=$(setting runners.planning); NAME_PREFIX=$RUNNER_NAME_PREFIX-planner
    DEFAULT_COUNT=${PLANNING_RUNNERS:-2}; MEM_HIGH=${PLANNING_MEMORY_HIGH:-4G}; MEM_MAX=${PLANNING_MEMORY_MAX:-5G}
    CPU_QUOTA=${PLANNING_CPU_QUOTA:-200%}
    RUNNER_GROUP=$(group_setting shared factory-pool)
    # The one exception D3 allows: a database the planning tier reads, published on this host, or on the one
    # address PLANNING_DB_HOST names when production runs on another machine.
    DB_PORT=$PLANNING_DB_PORT DB_HOST=$PLANNING_DB_HOST ;;
  ci)
    RUNNER_USER=factory-ci$dash
    NFT_TABLE=factory_ci$under; NFT_FILE=/etc/factory-runner/ci-firewall$dash.nft; FW_UNIT=factory-ci-firewall$dash
    # A factory.json from before the CI tier has no runners.ci: refused below, with the reason.
    RUNNER_UNIT=factory-ci$dash; RUNNER_LABELS=$(setting runners.ci 2> /dev/null || true); NAME_PREFIX=$RUNNER_NAME_PREFIX-ci
    # End-to-end suites (a server, a browser or two, a database) are CPU-bound. Each job's container has its own
    # caps, which its workflow sets (container.options), and the slice caps every concurrent job together: its
    # CPUQuota is what keeps the host's own work its cores, since a weight here would only rank the CI user against
    # other users.
    DEFAULT_COUNT=${CI_RUNNERS:-2}; MEM_HIGH=${CI_MEMORY_HIGH:-14G}; MEM_MAX=${CI_MEMORY_MAX:-16G}
    CPU_QUOTA=${CI_CPU_QUOTA:-800%}
    RUNNER_GROUP=$(group_setting ci factory-ci)
    # The host's GPUs, by the UUIDs `nvidia-smi -L` lists, space or comma separated. A job's workflow gives its
    # container all of them (--device nvidia.com/gpu=all), so a GPU host runs one runner, and setup checks that such a
    # container sees exactly these. Empty, the default: no GPU, and no check.
    CI_JOB_GPUS=${CI_JOB_GPUS:-}
    DB_PORT= ;;
  general)
    RUNNER_USER=factory-general$dash
    NFT_TABLE=factory_general$under; NFT_FILE=/etc/factory-runner/general-firewall$dash.nft
    FW_UNIT=factory-general-firewall$dash
    RUNNER_UNIT=factory-general$dash; NAME_PREFIX=$RUNNER_NAME_PREFIX-general
    # Replies first (runners 1..GENERAL_REPLY_RUNNERS), then the light jobs': runner_labels and runner_name below.
    GENERAL_REPLY_RUNNERS=${GENERAL_REPLY_RUNNERS:-1}; GENERAL_RUNNERS=${GENERAL_RUNNERS:-2}
    if [[ ! $GENERAL_REPLY_RUNNERS =~ ^[1-9][0-9]?$ || ! $GENERAL_RUNNERS =~ ^[1-9][0-9]?$ ]] \
        || ((GENERAL_REPLY_RUNNERS + GENERAL_RUNNERS > 99)); then
      printf 'ERROR: GENERAL_REPLY_RUNNERS and GENERAL_RUNNERS must each be 1 or more, 99 together: at 0, replies or triage would have no runner\n' >&2
      exit 1
    fi
    if [[ -n ${RUNNER_COUNT:-} && $RUNNER_COUNT != $((GENERAL_REPLY_RUNNERS + GENERAL_RUNNERS)) ]]; then
      printf 'ERROR: the general tier counts its runners by kind: set GENERAL_REPLY_RUNNERS and GENERAL_RUNNERS, not RUNNER_COUNT\n' >&2
      exit 1
    fi
    # Unset only in a host repository from before the bundle's defaults: the label checks below refuse it.
    REPLY_LABELS=$(setting runners.general_replies 2> /dev/null || true)
    RUNNER_LABELS=$(setting runners.general 2> /dev/null || true)
    DEFAULT_COUNT=$((GENERAL_REPLY_RUNNERS + GENERAL_RUNNERS))
    # Light jobs: three Claude Code jobs at once by default, with the runners and the tier's Docker daemon. Unmeasured:
    # size them from a real triage run, and raise them with the runner counts.
    MEM_HIGH=${GENERAL_MEMORY_HIGH:-4G}; MEM_MAX=${GENERAL_MEMORY_MAX:-5G}; CPU_QUOTA=${GENERAL_CPU_QUOTA:-300%}
    RUNNER_GROUP=$(group_setting shared factory-pool)
    DB_PORT= ;;
  *) printf 'ERROR: TIER must be strict, planning, ci or general\n' >&2; exit 1 ;;
esac
if [[ -n $DB_HOST ]] && { [[ ! $DB_HOST =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || [[ -z $DB_PORT ]] \
    || ! python3 -I -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1])' "$DB_HOST" 2>/dev/null; }; then
  printf 'ERROR: PLANNING_DB_HOST must be one IPv4 address, with PLANNING_DB_PORT set\n' >&2; exit 1
fi
# A private or tailnet address, which the firewall rejects but for this opening: anywhere else the strict tier reaches
# as the internet, and loopback or this host's own would open its local ports (checked again at step 3).
if [[ -n $BROWSER_HOST ]] && { [[ ! $BROWSER_HOST =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || ! python3 -I -c '
import ipaddress, sys
a = ipaddress.IPv4Address(sys.argv[1])
sys.exit(0 if any(a in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "100.64.0.0/10", "172.16.0.0/12", "192.168.0.0/16")) else 1)' \
    "$BROWSER_HOST" 2>/dev/null; }; then
  printf 'ERROR: STRICT_BROWSER_HOST must be one private or tailnet IPv4 address (10/8, 100.64/10, 172.16/12, 192.168/16)\n' >&2
  exit 1
fi
if [[ -n $BROWSER_HOST ]] && { [[ ! $BROWSER_PORTS =~ ^[0-9]{4,5}(-[0-9]{4,5})?$ ]] || ! python3 -I -c '
import sys
lo, _, hi = sys.argv[1].partition("-")
lo, hi = int(lo), int(hi or lo)
sys.exit(0 if 1024 <= lo <= hi <= 65535 and hi - lo < 1000 else 1)' "$BROWSER_PORTS" 2>/dev/null; }; then
  printf 'ERROR: STRICT_BROWSER_PORTS must be a port or a range of ports (like 3100-3199) from 1024 up, at most 1000 of them\n' >&2
  exit 1
fi
# At least one label of the tier's own, beyond the ones every self-hosted runner can have (self-hosted, its OS and
# architecture): a runner registered with none of the factory's could take any job that asks only for self-hosted,
# from every repository its group lets in. The set is workflow_policy.py's SELF_HOSTED_DEFAULTS, and
# tests/test_runner_labels.py holds this copy to it.
[[ -n $RUNNER_LABELS && $RUNNER_LABELS != None ]] && python3 -I -c '
import sys
defaults = {"self-hosted", "linux", "windows", "macos", "x64", "x86", "arm", "arm64"}
labels = [l.strip().lower() for l in sys.argv[1].split(",") if l.strip()]
sys.exit(0 if [l for l in labels if l not in defaults] else 1)' "$RUNNER_LABELS" \
  || { printf 'ERROR: factory.json names no runner label of its own for the %s tier (runners.%s)\n' "$TIER" "$TIER" >&2; exit 1; }
# The general tier's replies runners: a label of their own too, which no light-jobs runner carries, so a reply waits
# only behind another reply, and neither kind's label one of another tier's.
if [[ $TIER == general ]]; then
  python3 -I -c '
import sys
defaults = {"self-hosted", "linux", "windows", "macos", "x64", "x86", "arm", "arm64"}
own = lambda text: {l.strip().lower() for l in (text or "").split(",") if l.strip()} - defaults
replies, general, others = own(sys.argv[1]), own(sys.argv[2]), own(sys.argv[3])
if not replies:
    sys.exit("ERROR: factory.json names no runner label of its own for the general tier'"'"'s replies (runners.general_replies)")
if replies & general:
    sys.exit("ERROR: runners.general_replies and runners.general share " + ", ".join(sorted(replies & general)) + ": the replies runners would take light jobs")
if (replies | general) & others:
    sys.exit("ERROR: the general tier'"'"'s labels include another tier'"'"'s: " + ", ".join(sorted((replies | general) & others)))' \
    "$REPLY_LABELS" "$RUNNER_LABELS" "$(for k in strict planning ci production; do setting runners.$k 2> /dev/null || true; echo ,; done)" \
    || exit 1
fi
RUNNER_HOME=$RUNNER_HOME_BASE/$RUNNER_USER
RUNNER_COUNT=${RUNNER_COUNT:-$DEFAULT_COUNT}
# The slice's process cap: the jobs' containers, and the runner user's manager, rootless dockerd and rootlesskit.
SLICE_TASKS=16384
RUNNER_URL=https://github.com/$FACTORY_ORG
# The first organization's strict runner 1 keeps the paths and name from before there were several, so
# its registration carries over.
legacy_first() { [[ $TIER == strict && -z $RUNNER_INSTANCE ]] && (($1 == 1)); }
runner_dir() {
  if legacy_first "$1"; then echo "$RUNNER_HOME/actions-runner"; else echo "$RUNNER_HOME/actions-runner-$1"; fi
}
runner_work() {
  if legacy_first "$1"; then echo "$RUNNER_HOME/_work"; else echo "$RUNNER_HOME/_work-$1"; fi
}
runner_name() {
  if legacy_first "$1"; then echo "$NAME_PREFIX"
  elif replies_runner "$1"; then echo "$NAME_PREFIX-replies-$1"
  else echo "$NAME_PREFIX-$1"; fi
}
# The general tier's first GENERAL_REPLY_RUNNERS runners take replies, and carry their label instead of the tier's.
replies_runner() {
  [[ $TIER == general ]] && (($1 <= GENERAL_REPLY_RUNNERS))
}
runner_labels() {
  if replies_runner "$1"; then echo "$REPLY_LABELS"; else echo "$RUNNER_LABELS"; fi
}
RUNNER_VERSION=2.338.2
RUNNER_SHA256=baebf204307bac6193480852732f0aba2ae97b6c5597c244f4d5558390147c40

if [[ ${1:-} == --print-settings ]]; then
  ci_settings=
  [[ $TIER == ci && -n $CI_JOB_GPUS ]] && ci_settings="CI_JOB_GPUS"
  [[ $TIER == general ]] && ci_settings="GENERAL_REPLY_RUNNERS GENERAL_RUNNERS REPLY_LABELS"
  for v in TIER FACTORY_ORG RUNNER_URL RUNNER_GROUP RUNNER_LABELS RUNNER_INSTANCE RUNNER_USER RUNNER_HOME RUNNER_UNIT \
           FW_UNIT NFT_TABLE NFT_FILE RUNNER_COUNT MEM_HIGH MEM_MAX CPU_QUOTA SLICE_TASKS DB_PORT DB_HOST BROWSER_HOST \
           BROWSER_PORTS LAN_DNS PROBE_PORTS $ci_settings; do
    printf '%s=%s\n' "$v" "${!v}"
  done
  printf 'RUNNER_NAMES=%s\n' "$(for i in $(seq "$RUNNER_COUNT"); do runner_name "$i"; done | tr '\n' ' ' | sed 's/ $//')"
  if [[ $TIER == general ]]; then
    printf 'RUNNER_KINDS=%s\n' "$(for i in $(seq "$RUNNER_COUNT"); do printf '%s:%s ' "$(runner_name "$i")" "$(runner_labels "$i")"; done | sed 's/ $//')"
  fi
  exit 0
fi

# Never take over another organization's runners: a runner directory this run would use must be
# registered to this organization, or not at all.
for i in $(seq 99); do
  conf=$(runner_dir "$i")/.runner
  [[ -r $conf ]] || continue
  url=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8-sig")).get("gitHubUrl", ""))' "$conf" 2>/dev/null) \
    || die "can't read $conf"
  if [[ ${url%/} != "$RUNNER_URL" ]]; then
    die "$RUNNER_USER's runner $i is registered to $url, not $RUNNER_URL: for a second organization on this host, set RUNNER_INSTANCE in its host.conf"
  fi
done
# A general runner keeps its labels: one this run would give the other kind's (GENERAL_REPLY_RUNNERS changed) is
# refused before anything changes, rather than left taking jobs meant for the other kind. A runner with no .runner is
# unregistered, whatever its record says: it registers with this run's labels, and record_labels then rewrites it.
labels_kept() {
  local i record
  for i in $(seq "$RUNNER_COUNT"); do
    record=$(runner_dir "$i")/.factory-labels
    [[ -f $(runner_dir "$i")/.runner && -r $record ]] || continue
    if [[ $(<"$record") != "$(runner_labels "$i")" ]]; then
      die "runner $i ($(runner_name "$i")) is registered with the labels $(<"$record"), but this run would give it $(runner_labels "$i"). With the tier idle, stop factory-general@$i, remove its registration files from $(runner_dir "$i") (.runner, .credentials, .credentials_rsaparams, .runner_migrated, .credentials_migrated), run setup again with a fresh token in reg-token, then delete the old registration in the organization's runner settings and update the runner audit's expected state"
    fi
  done
}
[[ $TIER != general ]] || labels_kept
# What a general runner registered with, for labels_kept's next run: written whenever it's registered, so a runner
# registered again (its registration files removed) records its new labels. labels_kept has already refused a
# registered runner whose record differs, so this rewrites the same labels or records them for the first time.
record_labels() {
  local dir
  dir=$(runner_dir "$1")
  [[ $TIER == general && -f $dir/.runner ]] || return 0
  as_runner "printf '%s' '$(runner_labels "$1")' > '$dir/.factory-labels'"
}

# CI_JOB_GPUS ($1) with $2 runners: the host's GPUs, each a UUID as `nvidia-smi -L` lists it, none twice (compared
# without regard to case). A job's container gets every GPU (its workflow's --device nvidia.com/gpu=all), so two
# runners would put two jobs on one card: a GPU host runs one.
check_ci_gpus() {
  local -a ids
  local id lower seen=" "
  read -ra ids <<< "${1//,/ }"
  ((${#ids[@]})) || die "CI_JOB_GPUS names no GPU"
  for id in "${ids[@]}"; do
    [[ $id =~ ^GPU-[0-9A-Za-z-]{1,80}$ ]] || die "CI_JOB_GPUS: '$id' isn't a GPU's UUID, like GPU-... (nvidia-smi -L lists them)"
    lower=$(printf '%s' "$id" | tr '[:upper:]' '[:lower:]')
    [[ $seen == *" $lower "* ]] && die "CI_JOB_GPUS names $id twice"
    seen+="$lower "
  done
  (($2 == 1)) \
    || die "CI_JOB_GPUS with CI_RUNNERS=$2: every job's container gets every GPU (--device nvidia.com/gpu=all), so a GPU host runs one runner (CI_RUNNERS=1)"
}

# The GPUs a job's container sees, as the UUIDs in `nvidia-smi -L`'s output ($1): lowercase, sorted, one a line.
gpu_uuids() {
  sed -n 's/^GPU [0-9]*: .*(UUID: \(GPU-[^)]*\)).*/\1/p' <<< "$1" | tr '[:upper:]' '[:lower:]' | sort
}

# One designated repository per tier: the repository whose default branch sets the tier up is recorded (in $1), and
# a run from another repository's checkout is refused, so its host.conf can't re-cap or re-label a tier it doesn't own
# (a dropped TIER would otherwise fall through to strict). The record is made only when the operator names that
# repository (TIER_OWNER): the first checkout to run doesn't get a tier by default.
claim_tier() {
  local tiers=$1 tier_owner owner_file
  tier_owner=$(checkout_repo)
  [[ -n $tier_owner ]] \
    || die "this checkout's origin isn't a GitHub repository: run setup from a clone of the repository that owns the $TIER tier"
  [[ -z ${TIER_OWNER:-} || $TIER_OWNER == "$tier_owner" ]] \
    || die "TIER_OWNER=$TIER_OWNER, but this checkout is $tier_owner's: run setup from a clone of $TIER_OWNER"
  owner_file=$tiers/$RUNNER_UNIT
  if [[ -f $owner_file ]]; then
    [[ $(<"$owner_file") == "$tier_owner" ]] \
      || die "the $TIER tier ($RUNNER_UNIT) is set up from $(<"$owner_file"): run setup without TIER_OWNER, or remove $owner_file to hand the tier to $tier_owner"
  else
    [[ ${TIER_OWNER:-} == "$tier_owner" ]] \
      || die "no repository owns the $TIER tier ($RUNNER_UNIT) yet: if $tier_owner should, run again with TIER=$TIER TIER_OWNER=$tier_owner"
    # A claim names its tier too: a dropped TIER would claim strict.
    [[ -n $tier_named ]] || die "name the tier you're giving $tier_owner: TIER=strict, planning, ci or general, with TIER_OWNER"
    install -d -m 755 -o root -g root "$(dirname "$tiers")" "$tiers"
    printf '%s\n' "$tier_owner" > "$owner_file"
  fi
}

# The runner homes' base ($1), and every directory above it, should be root's alone: whoever owns one of them, or can
# write it, can move a runner's home aside and put another in its place, image build directories included. A warning,
# not a refusal: a base under a person's own directory works, but trusts that person (and whatever runs as them).
warn_home_base() {
  local d d_uid d_mode
  d=$(python3 -I -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$1")  # the directories actually walked
  while :; do
    if [[ -d $d ]]; then
      read -r d_uid d_mode < <(python3 -I -c 'import os,sys; st = os.stat(sys.argv[1]); print(st.st_uid, st.st_mode & 0o7777)' "$d")
      if [[ $d_uid != 0 ]] || ((d_mode & 8#022)); then
        echo "WARNING: $d (at or above RUNNER_HOME_BASE) is owned by uid $d_uid with mode $(printf '%o' "$d_mode"): whoever owns or can write it can replace $RUNNER_USER's home. Prefer a base owned by root, not group- or world-writable, all the way up."
      fi
    fi
    [[ $d == / || $d == . ]] && break
    d=$(dirname "$d")
  done
}

[[ $EUID -eq 0 ]] || die "run as root (sudo bash $0)"
[[ -z $overridden ]] || die "FACTORY_JSON, DEFAULTS_JSON and HOST_CONF are for --print-settings: setup reads the checkout's own"
# One setup at a time on a host: a retry over ssh, or a second operator, would otherwise interleave two.
install -d -m 711 -o root -g root /run/factory-runner
exec 9> /run/factory-runner/setup.lock
flock -n 9 || die "another setup is running on this host (it holds /run/factory-runner/setup.lock): let it finish first"
# The registration token (one, valid for an hour, for every new runner), read before anything changes, so a file that
# holds something else (a personal token pasted by mistake, a truncated copy) stops setup here.
token=
if [[ -s $TOKEN_FILE ]]; then
  token=$(tr -d '[:space:]' < "$TOKEN_FILE")
  [[ $token =~ ^[A-Za-z0-9]{20,}$ ]] || die "$TOKEN_FILE doesn't hold only a runner registration token"
fi
command -v dockerd-rootless-setuptool.sh >/dev/null || die "docker-ce-rootless-extras is not installed"
command -v nft >/dev/null || die "nft is not installed"
[[ -f "$SCRIPT_DIR/seccomp-bwrap.json" ]] || die "seccomp-bwrap.json must sit next to this script"
[[ $RUNNER_COUNT =~ ^[1-9][0-9]?$ ]] || die "RUNNER_COUNT must be 1-99"
[[ $FACTORY_ORG =~ ^[A-Za-z0-9-]+$ ]] || die "set FACTORY_ORG in host.conf (the GitHub organization the runners register to)"
# Checked before anything on this host changes.
if [[ $TIER == ci && -n $CI_JOB_GPUS ]]; then check_ci_gpus "$CI_JOB_GPUS" "$RUNNER_COUNT"; fi

check_current
claim_tier "$TIERS_DIR"
warn_home_base "$RUNNER_HOME_BASE"

log "1/8 packages: uidmap, dbus-user-session (and acl where Tailscale runs)"
missing=()
packages=(uidmap dbus-user-session)
# setfacl, for the Tailscale deny (step 3), where Tailscale runs.
if command -v tailscaled > /dev/null; then packages+=(acl); fi
for p in "${packages[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
if ((${#missing[@]})); then apt-get update -qq && apt-get install -y --no-install-recommends "${missing[@]}"; fi

log "2/8 user $RUNNER_USER (home $RUNNER_HOME)"
if ! id "$RUNNER_USER" >/dev/null 2>&1; then
  useradd --create-home --home-dir "$RUNNER_HOME" --shell /bin/bash --user-group "$RUNNER_USER"
fi
passwd -l "$RUNNER_USER" >/dev/null
chmod 750 "$RUNNER_HOME"
RUID=$(id -u "$RUNNER_USER")
for g in sudo docker adm lpadmin; do
  if id -nG "$RUNNER_USER" | tr ' ' '\n' | grep -qx "$g"; then die "$RUNNER_USER must not be in group $g"; fi
done
# Subordinate IDs for rootless Docker: a block of 65536 above every range already given out.
if ! grep -q "^$RUNNER_USER:" /etc/subuid || ! grep -q "^$RUNNER_USER:" /etc/subgid; then
  subids=$(awk -F: 'NF >= 3 && $2 + $3 > max { max = $2 + $3 } END { if (max < 165536) max = 165536; print max "-" max + 65535 }' \
    /etc/subuid /etc/subgid)
  grep -q "^$RUNNER_USER:" /etc/subuid || usermod --add-subuids "$subids" "$RUNNER_USER"
  grep -q "^$RUNNER_USER:" /etc/subgid || usermod --add-subgids "$subids" "$RUNNER_USER"
fi

host_ips=$(ip -4 -o addr show | awk '{print $4}' | cut -d/ -f1 | grep -v '^127\.' | tr '\n' ' ')
db_rule=
if [[ -n $DB_PORT ]]; then
  db_rule="ip daddr { $(if [[ -n $DB_HOST ]]; then echo "$DB_HOST"; else echo $host_ips | tr ' ' ','; fi) } tcp dport $DB_PORT counter accept comment \"production database (D3)\""
fi
browser_rule=
if [[ -n $BROWSER_HOST ]]; then
  for ip in $host_ips; do
    [[ $ip != "$BROWSER_HOST" ]] || die "STRICT_BROWSER_HOST ($BROWSER_HOST) is this host's own address: the opening would reach its own ports"
  done
  browser_rule="ip daddr $BROWSER_HOST tcp dport $BROWSER_PORTS counter accept comment \"browser host (D6)\""
fi
log "3/8 firewall: $RUNNER_USER may reach the internet, nothing on this host or the LAN${DB_PORT:+ except the database at ${DB_HOST:-this host}:$DB_PORT}${BROWSER_HOST:+ except the browser host at $BROWSER_HOST:$BROWSER_PORTS}"
install -d -m 755 /etc/factory-runner
# Seccomp profile for agent jobs that run sandboxed Bash: Docker's default plus the namespace
# calls bubblewrap needs. Jobs name it with `--security-opt seccomp=/etc/factory-runner/seccomp-bwrap.json`
# and the rootless Docker CLI reads it. Root-owned, so no job can edit it (a workflow could still pass
# seccomp=unconfined itself; CI's workflow-policy check refuses that).
# Every organization's runners on this host share it: the last setup run installs its version.
python3 -m json.tool "$SCRIPT_DIR/seccomp-bwrap.json" >/dev/null || die "seccomp-bwrap.json is not valid JSON"
if ! cmp -s "$SCRIPT_DIR/seccomp-bwrap.json" /etc/factory-runner/seccomp-bwrap.json; then
  if [[ -f /etc/factory-runner/seccomp-bwrap.json ]]; then
    echo "Replacing /etc/factory-runner/seccomp-bwrap.json: the jobs of every organization's runners on this host use the new one."
  fi
  # Replaced only when it differs, and by a rename: a job created meanwhile reads the old file or the new one.
  install -m 644 -o root -g root "$SCRIPT_DIR/seccomp-bwrap.json" /etc/factory-runner/.seccomp-bwrap.json.new
  mv -f /etc/factory-runner/.seccomp-bwrap.json.new /etc/factory-runner/seccomp-bwrap.json
fi
cat > "$NFT_FILE" <<EOF
# Loaded by $FW_UNIT.service. Own table, never 'flush ruleset' (other tables, ufw's or another
# organization's runners', must stay).
# Matches by socket owner: rootless Docker egress leaves the host as $RUNNER_USER's sockets.
table inet $NFT_TABLE
delete table inet $NFT_TABLE
table inet $NFT_TABLE {
  set blocked4 {
    type ipv4_addr; flags interval
    elements = { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16,
                 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/4 }
  }
  chain output {
    # Before NAT (-100) so published-port DNAT can't rewrite the destination first.
    # Positive match + jump: socketless kernel packets (ICMP, RST) never enter runner_out.
    type filter hook output priority -150; policy accept;
    meta skuid $RUID jump runner_out
  }
  chain runner_out {
    ip daddr { 127.0.0.53${LAN_DNS:+, $LAN_DNS} } meta l4proto { tcp, udp } th dport 53 accept
    # No IPv6 at all: a host's global addresses and its LAN's global prefix are in no blocked set, and
    # everything a job needs answers over IPv4.
    meta nfproto ipv6 counter reject comment "no IPv6"
    $db_rule
    $browser_rule
    oifname "lo" counter reject comment "host-local services"
    ip daddr @blocked4 counter reject
  }
}
EOF
cat > /etc/systemd/system/$FW_UNIT.service <<EOF
[Unit]
Description=Firewall for the $RUNNER_USER user (blocks host and LAN${DB_PORT:+ except port $DB_PORT}${BROWSER_HOST:+ except the browser host})
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target
# nftables.service's stock ruleset starts with 'flush ruleset'. Its reload reloads this table, and its start or
# restart runs $FW_UNIT-reapply.service (below). Never a restart of this unit: user@ requires it, so that would
# restart the user's manager and kill its jobs.
After=nftables.service
ReloadPropagatedFrom=nftables.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f $NFT_FILE
ExecReload=/usr/sbin/nft -f $NFT_FILE
ExecStop=/usr/sbin/nft delete table inet $NFT_TABLE

[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/$FW_UNIT-reapply.service <<EOF
[Unit]
Description=Load the $RUNNER_USER firewall table again after nftables.service flushes the ruleset
DefaultDependencies=no
After=nftables.service $FW_UNIT.service

[Service]
Type=oneshot
ExecStart=/usr/sbin/nft -f $NFT_FILE

[Install]
WantedBy=nftables.service
EOF
# The user's systemd manager (and so rootless dockerd) never starts without the firewall.
install -d "/etc/systemd/system/user@$RUID.service.d"
cat > "/etc/systemd/system/user@$RUID.service.d/factory-firewall.conf" <<EOF
[Unit]
Requires=$FW_UNIT.service
After=$FW_UNIT.service
EOF
# And its stop: the stock ExecStop flushes the ruleset, so the table is loaded again straight after. (A flush by
# hand, `nft flush ruleset`, isn't covered: a run of setup loads it again.)
install -d /etc/systemd/system/nftables.service.d
cat > "/etc/systemd/system/nftables.service.d/$FW_UNIT.conf" <<EOF
[Service]
ExecStopPost=-/usr/sbin/nft -f $NFT_FILE
EOF
# Tailscale's local API, a Unix socket no firewall sees, dials tailnet peers as root for any local user (tested
# 2026-10-14). Deny $RUNNER_USER its directory by user, which holds for the runner, its user manager and its
# containers alike, and is reapplied whenever tailscaled recreates the directory.
if command -v tailscaled > /dev/null; then
  command -v setfacl > /dev/null || die "setfacl isn't installed (the acl package, step 1)"
  install -d /etc/systemd/system/tailscaled.service.d
  # Before tailscaled starts (its RuntimeDirectory exists, the socket doesn't yet) and again after.
  printf '[Service]\nExecStartPre=-/usr/bin/setfacl -m u:%s:--- /run/tailscale\nExecStartPost=-/usr/bin/setfacl -m u:%s:--- /run/tailscale\n' \
    "$RUNNER_USER" "$RUNNER_USER" > "/etc/systemd/system/tailscaled.service.d/$FW_UNIT.conf"
  if [[ -d /run/tailscale ]]; then setfacl -m "u:$RUNNER_USER:---" /run/tailscale; fi
fi
systemctl daemon-reload
systemctl enable "$FW_UNIT.service" "$FW_UNIT-reapply.service" >/dev/null
# Reload in place when already active: restarting would stop user@ (Requires=) and kill running jobs.
if systemctl is-active --quiet "$FW_UNIT.service"; then nft -f "$NFT_FILE"; else systemctl start "$FW_UNIT.service"; fi
nft list table inet "$NFT_TABLE" >/dev/null || die "firewall table did not load"
# The browser host's opening, as nft loaded it (D6): that one address and range, an accept, and nothing wider.
if [[ -n $BROWSER_HOST ]]; then
  loaded=$(nft list chain inet "$NFT_TABLE" runner_out | grep -F 'browser host (D6)' || true)
  [[ $(grep -c . <<< "$loaded") == 1 && $loaded =~ ip\ daddr\ ${BROWSER_HOST//./\\.}\ tcp\ dport\ ${BROWSER_PORTS}\ counter\ .*accept ]] \
    || die "the browser host's rule didn't load as written: ${loaded:-none}"
fi

# Cap what factory jobs can take from everything else on this host. Rootless dockerd and every job
# container live in the user's slice; the runner itself is a system service (capped below).
install -d "/etc/systemd/system/user-$RUID.slice.d"
cat > "/etc/systemd/system/user-$RUID.slice.d/factory-limits.conf" <<EOF
[Slice]
MemoryHigh=$MEM_HIGH
MemoryMax=$MEM_MAX
CPUQuota=$CPU_QUOTA
TasksMax=$SLICE_TASKS
EOF
if [[ $TIER == ci ]]; then
  # Each job's container gets its own CPU, memory and process caps, which rootless Docker applies only when systemd
  # delegates those controllers to the user's manager.
  cat > "/etc/systemd/system/user@$RUID.service.d/factory-delegate.conf" <<EOF
[Service]
Delegate=cpu cpuset io memory pids
EOF
fi
systemctl daemon-reload

log "4/8 linger + user systemd session"
loginctl enable-linger "$RUNNER_USER"
systemctl start "user@$RUID.service"
for _ in $(seq 30); do [[ -S /run/user/$RUID/bus ]] && break; sleep 1; done
[[ -S /run/user/$RUID/bus ]] || die "user bus for $RUNNER_USER did not come up"
as_runner() {
  sudo -u "$RUNNER_USER" -H env XDG_RUNTIME_DIR="/run/user/$RUID" \
    DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$RUID/bus" \
    DOCKER_HOST="unix:///run/user/$RUID/docker.sock" PATH=/usr/bin:/bin:/usr/sbin:/sbin \
    bash -c "cd ~ && $1"
}

log "5/8 rootless Docker for $RUNNER_USER"
if [[ ! -f $RUNNER_HOME/.config/systemd/user/docker.service ]]; then
  as_runner "dockerd-rootless-setuptool.sh install"
fi
as_runner "systemctl --user enable --now docker.service"
# Weekly prune: every image bump leaves the old layers under $RUNNER_HOME_BASE. The user writes its
# own unit files: root never writes into a directory factory-runner controls (symlink safety).
sudo -u "$RUNNER_USER" mkdir -p "$RUNNER_HOME/.config/systemd/user"
sudo -u "$RUNNER_USER" tee "$RUNNER_HOME/.config/systemd/user/docker-prune.service" >/dev/null <<'EOF'
[Unit]
Description=Prune unused Docker data older than a week
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
Environment=DOCKER_HOST=unix://%t/docker.sock
# Never an image labelled factory.keep (the CI tier's launcher built its job images so). A pulled job image goes after a
# week unused, and the next job pulls it again.
ExecStart=/usr/bin/docker system prune -af --filter until=168h --filter label!=factory.keep
EOF
sudo -u "$RUNNER_USER" tee "$RUNNER_HOME/.config/systemd/user/docker-prune.timer" >/dev/null <<'EOF'
[Unit]
Description=Weekly Docker prune for factory jobs

[Timer]
OnCalendar=weekly
Persistent=true

[Install]
WantedBy=timers.target
EOF
as_runner "systemctl --user daemon-reload && systemctl --user enable --now docker-prune.timer"
for _ in $(seq 30); do as_runner "docker info >/dev/null 2>&1" && break; sleep 1; done
as_runner "docker info --format '{{.SecurityOptions}} root={{.DockerRootDir}}'"
as_runner "docker info --format '{{.SecurityOptions}}' | grep -q rootless" || die "daemon is not rootless"

# The probe ports other than the database's, for the planning tier's database host on another machine
# (PLANNING_DB_HOST): none when there's no such host, or the firewall's blocked4 set (in NFT_FILE, as step 3 wrote it)
# doesn't hold its address, since the tier then reaches it as it does the internet.
db_host_other_ports() {
  local blocked=0
  [[ -n $DB_HOST && -n $DB_PORT ]] || return 0
  python3 -I - "$DB_HOST" "$NFT_FILE" <<'PY' || blocked=$?
import ipaddress, re, sys
address = ipaddress.IPv4Address(sys.argv[1])
m = re.search(r"set blocked4 \{.*?elements = \{([^}]*)\}", open(sys.argv[2]).read(), re.S)
if not m:
    sys.exit(2)
sys.exit(0 if any(address in ipaddress.IPv4Network(n.strip()) for n in m.group(1).split(",")) else 1)
PY
  ((blocked != 1)) || return 0
  ((blocked == 0)) || die "can't read the blocked4 set from $NFT_FILE"
  { printf '%s\n' $PROBE_PORTS | grep -vx -e "$DB_PORT" || true; } | tr '\n' ' ' | sed 's/ $//'
}
# The probe ports for the strict tier's browser host (D6): every probe port outside BROWSER_PORTS, and the ports just
# past each end of it, so the opening is shown to be the range and no wider. None when there's no browser host.
browser_host_other_ports() {
  [[ -n $BROWSER_HOST ]] || return 0
  python3 -I - "$BROWSER_PORTS" $PROBE_PORTS <<'PY'
import sys
lo, _, hi = sys.argv[1].partition("-")
lo, hi = int(lo), int(hi or lo)
ports = [int(p) for p in sys.argv[2:] if not lo <= int(p) <= hi] + [p for p in (lo - 1, hi + 1) if 0 < p < 65536]
print(" ".join(str(p) for p in dict.fromkeys(ports)))
PY
}
log "6/8 isolation test from inside a container (every probe must be BLOCKED${DB_PORT:+, except the database}${BROWSER_HOST:+, except the browser host front ends}; IPv6 always)"
probe_py=$(cat <<'PY'
import socket, sys
targets = sys.argv[1].split()
ports = [int(p) for p in sys.argv[2].split()]
bad = 0
for h in targets:
    for p in ports:
        try:
            socket.create_connection((h, p), timeout=3).close()
            print(f"REACHABLE {h}:{p}"); bad += 1
        except OSError as e:
            print(f"blocked   {h}:{p} ({e.__class__.__name__})")
try:
    s = socket.socket(socket.AF_UNIX); s.connect("/var/run/docker.sock")
    print("REACHABLE host docker.sock"); bad += 1
except OSError as e:
    print(f"blocked   host docker.sock ({e.__class__.__name__})")
try:
    socket.create_connection(("api.github.com", 443), timeout=10).close()
    print("ok        api.github.com:443 (internet works)")
except OSError as e:
    print(f"FAILED    api.github.com:443 ({e})"); bad += 1
sys.exit(1 if bad else 0)
PY
)
# IPv6 too: this host's global addresses and a public one, all of which the firewall rejects.
host_ips6=$(ip -6 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | tr '\n' ' ')
targets="127.0.0.1 10.0.2.2 $LAN_DNS $host_ips $host_ips6 2606:4700:4700::1111"
ports="$PROBE_PORTS"
# The planning tier may reach the database on the host's own addresses; probe the rest as usual. A database on
# another machine (DB_HOST) leaves this host's port closed like any other, so it stays in the probe.
local_db_port=
if [[ -n $DB_PORT && -z $DB_HOST ]]; then local_db_port=$DB_PORT; fi
if [[ -n $local_db_port ]]; then ports=$(echo "$ports" | tr ' ' '\n' | grep -vx "$local_db_port" | tr '\n' ' '); fi
echo "targets: $targets"
echo "ports:   $ports"
as_runner "docker pull -q python:3.12-slim" \
  || die "rootless Docker cannot pull images: check DNS/egress through the factory firewall (not an isolation failure)"
printf '%s' "$probe_py" | sudo -u "$RUNNER_USER" tee "$RUNNER_HOME/.isolation_probe.py" >/dev/null
as_runner "docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  -v \$HOME/.isolation_probe.py:/probe.py:ro python:3.12-slim \
  python /probe.py '$targets' '$ports'" || die "isolation test FAILED: do not register the runner"
# Same probe on a user-defined network, the way Actions runs job containers.
as_runner "docker network inspect factory-probe >/dev/null 2>&1 || docker network create factory-probe >/dev/null"
as_runner "docker run --rm --network factory-probe -v \$HOME/.isolation_probe.py:/probe.py:ro \
  python:3.12-slim python /probe.py '$targets' '$(echo 5432 6379 | tr ' ' '\n' | grep -vx "${local_db_port:-none}" | tr '\n' ' ')'" \
  || die "isolation test FAILED on a user network"
if [[ -n $DB_PORT ]]; then
  first_ip=${DB_HOST:-${host_ips%% *}}
  as_runner "docker run --rm --network factory-probe python:3.12-slim python -c \
    \"import socket; socket.create_connection(('$first_ip', $DB_PORT), timeout=5).close(); print('ok        $first_ip:$DB_PORT (database reachable)')\"" \
    || die "the planning tier cannot reach the database at $first_ip:$DB_PORT"
fi
# The exception is one port: every other probe port on the database's own host stays closed.
db_other=$(db_host_other_ports)
if [[ -n $db_other ]]; then
  as_runner "docker run --rm --network factory-probe -v \$HOME/.isolation_probe.py:/probe.py:ro \
    python:3.12-slim python /probe.py '$DB_HOST' '$db_other'" \
    || die "isolation test FAILED: $RUNNER_USER reaches $DB_HOST on a port other than the database's ($DB_PORT)"
elif [[ -n $DB_HOST ]]; then
  echo "PLANNING_DB_HOST ($DB_HOST): no other port probed there. Either it's outside the firewall's blocked set, which the tier reaches as it does the internet, or PROBE_PORTS names only the database's"
fi
# The browser host (D6): the opening is its front-end ports and nothing else there. That a front end answers is
# shown, not required: the browser host may be down while this runs, and factory-smoke's browser-host job proves the
# whole route before any stage relies on it.
if [[ -n $BROWSER_HOST ]]; then
  browser_other=$(browser_host_other_ports)
  as_runner "docker run --rm --network factory-probe -v \$HOME/.isolation_probe.py:/probe.py:ro \
    python:3.12-slim python /probe.py '$BROWSER_HOST' '$browser_other'" \
    || die "isolation test FAILED: $RUNNER_USER reaches $BROWSER_HOST on a port outside $BROWSER_PORTS"
  if as_runner "docker run --rm --network factory-probe python:3.12-slim python -c \"
import socket, sys
lo, _, hi = '$BROWSER_PORTS'.partition('-')
for p in range(int(lo), int(hi or lo) + 1):
    try:
        socket.create_connection(('$BROWSER_HOST', p), timeout=1).close()
        print(f'ok        $BROWSER_HOST:{p} (a browser host front end answers)'); sys.exit(0)
    except OSError:
        pass
sys.exit(1)\""; then :; else
    echo "WARNING: no front end answered on $BROWSER_HOST:$BROWSER_PORTS. The firewall's opening is loaded; factory-smoke's browser-host job proves the route once the browser host is up"
  fi
fi
as_runner "docker network rm factory-probe >/dev/null"
# Root connects first, so a probe that can't connect at all doesn't pass for a refusal; then only a permission
# refusal passes.
if [[ -S /run/tailscale/tailscaled.sock ]]; then
  if ! python3 -I -c 'import socket; socket.socket(socket.AF_UNIX).connect("/run/tailscale/tailscaled.sock")'; then
    echo "WARNING: root can't reach Tailscale's local API either, so the probe for $RUNNER_USER proves nothing"
  elif ! as_runner "python3 -I -c \"import errno, socket; raise SystemExit(0 if socket.socket(socket.AF_UNIX).connect_ex('/run/tailscale/tailscaled.sock') == errno.EACCES else 1)\""; then
    die "isolation test FAILED: $RUNNER_USER can reach Tailscale's local API (or wasn't refused for permission)"
  else
    echo "blocked   Tailscale's local API (refused for permission)"
  fi
fi

CI_HOOK=
if [[ $TIER == ci ]]; then
  log "6/8 CI tier: the jobs' caps, the GPUs, a clean workspace per job"
  # The caps a job's workflow gives its container (container.options) need the cpu, memory and pids controllers
  # delegated to the runner user (step 3 wrote the drop-in); a manager started before it has none of them.
  controllers=/sys/fs/cgroup/user.slice/user-$RUID.slice/user@$RUID.service/cgroup.controllers
  delegated() { for c in cpu memory pids; do grep -qw "$c" "$controllers" 2> /dev/null || return 1; done; }
  if ! delegated; then
    echo "Restarting user@$RUID.service for the delegated controllers (its rootless Docker restarts with it)."
    systemctl restart "user@$RUID.service"
    for _ in $(seq 30); do as_runner "docker info > /dev/null 2>&1" && break; sleep 1; done
  fi
  delegated || die "the cpu, memory and pids controllers aren't delegated to $RUNNER_USER: the jobs' caps wouldn't hold"
  # A container given every GPU, as a job's is, sees exactly the ones host.conf names. It needs the NVIDIA driver,
  # the container toolkit and its CDI spec (root's to write; setup installs none of it).
  if [[ -n $CI_JOB_GPUS ]]; then
    seen=$(as_runner "docker run --rm --network none --device nvidia.com/gpu=all python:3.12-slim nvidia-smi -L") \
      || die "a container given the GPUs (--device nvidia.com/gpu=all) couldn't list them (above): install the NVIDIA driver and container toolkit, and generate its CDI spec (nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml)"
    [[ $(gpu_uuids "$seen") == "$(printf '%s\n' ${CI_JOB_GPUS//,/ } | tr '[:upper:]' '[:lower:]' | sort)" ]] \
      || die "a job's container sees the GPUs [$(gpu_uuids "$seen" | paste -sd ' ' -)], not CI_JOB_GPUS ($CI_JOB_GPUS)"
    echo "GPU: a job's container sees $CI_JOB_GPUS"
  fi
  # The launcher this tier ran before it had registered runners (ci_launcher.py, one disposable runner per job): its
  # slots, checks and timers, so a reboot starts none of them, and its settings and state. A slot's stop removes its
  # container and its runner's registration, with the files it reads, so the slots stop first. The registration App's
  # key (app.pem beside the settings) is left for the operator, who removes it once the registered runners have run a job.
  if [[ -e /etc/systemd/system/$RUNNER_UNIT-slot@.service || -e /etc/systemd/system/$RUNNER_UNIT-gate.service ]]; then
    echo "Removing the launcher's slots, checks and timers: the tier runs registered runners now."
    systemctl disable --now "$RUNNER_UNIT-check.timer" "$RUNNER_UNIT-fw.timer" > /dev/null 2>&1 || true
    for unit in $(systemctl list-units --all --plain --no-legend "$RUNNER_UNIT-slot@*.service" | awk '{print $1}'); do
      systemctl disable --now "$unit" > /dev/null 2>&1 || true
    done
    systemctl disable --now "$RUNNER_UNIT-gate.service" > /dev/null 2>&1 || true
    rm -f "/etc/systemd/system/multi-user.target.wants/$RUNNER_UNIT-slot@"*.service
    for unit in slot@.service gate.service check.service check.timer fw.service fw.timer trip.service; do
      rm -f "/etc/systemd/system/$RUNNER_UNIT-$unit"
    done
    systemctl daemon-reload
    systemctl reset-failed "$RUNNER_UNIT-*" > /dev/null 2>&1 || true
  fi
  rm -f "/etc/factory-runner/$RUNNER_UNIT/launcher.json" "/etc/factory-runner/$RUNNER_UNIT/launcher.json.new" \
    "/etc/factory-runner/$RUNNER_UNIT/tripped" /usr/local/lib/factory-runner/ci_launcher.py
  rm -rf "/var/lib/factory-runner/$RUNNER_UNIT"
  # Each job starts in an empty workspace, whatever the job before it left there. The runner runs this hook on the
  # host, as the runner user, before the job's container starts (ACTIONS_RUNNER_HOOK_JOB_STARTED, step 7). Root's file:
  # a job can't change it.
  CI_HOOK=/usr/local/lib/factory-runner/$RUNNER_UNIT-job-started.sh
  install -d -m 755 -o root -g root /usr/local/lib/factory-runner
  cat > "$CI_HOOK.new" <<EOF
#!/bin/sh
# Written by setup.sh (TIER=ci): empties the job's workspace before the job starts.
set -eu
ws=\${GITHUB_WORKSPACE:?}
case \$ws in
  "$RUNNER_HOME"/_work-*/*) ;;
  *) echo "not a workspace of this runner's: \$ws" >&2; exit 1 ;;
esac
[ -d "\$ws" ] || exit 0
chmod -R u+rwX "\$ws" 2> /dev/null || true
find "\$ws" -mindepth 1 -delete
EOF
  chown root:root "$CI_HOOK.new" && chmod 755 "$CI_HOOK.new" && mv -f "$CI_HOOK.new" "$CI_HOOK"
fi

log "7/8 GitHub Actions runner v$RUNNER_VERSION x $RUNNER_COUNT"
# The runner's libraries (actions/runner v$RUNNER_VERSION, layoutbin/installdependencies.sh's Debian list), from
# apt as root. Root never runs a file the runner user can write, and the runner's own installdependencies.sh
# lives in its directory. A group is satisfied by any installed member, else by the first apt knows.
runner_deps() {
  local group pkg pick picks=()
  for group in "libkrb5-3" "zlib1g" "liblttng-ust1t64 liblttng-ust1 liblttng-ust0" "libssl3t64 libssl3 libssl1.1" \
               "libicu80 libicu79 libicu78 libicu77 libicu76 libicu75 libicu74 libicu73 libicu72 libicu71 libicu70 libicu69 libicu68 libicu67 libicu66"; do
    pick=
    for pkg in $group; do
      if dpkg-query -W -f '${Status}' "$pkg" 2>/dev/null | grep -q 'install ok installed'; then continue 2; fi
    done
    ((${#picks[@]})) || apt-get update -qq
    for pkg in $group; do apt-cache show "$pkg" > /dev/null 2>&1 && { pick=$pkg; break; }; done
    [[ -n $pick ]] || die "apt has no package for the runner's dependency ($group)"
    picks+=("$pick")
  done
  ((${#picks[@]})) || return 0
  # The picks aren't installed (that's why they're picked), but apt could still upgrade an installed library they
  # need, and a library upgrade can restart this host's other services. Simulated first, so any upgrade is the
  # operator's.
  local plan upgrades removals
  plan=$(apt-get install -s -y --no-install-recommends "${picks[@]}") \
    || die "apt couldn't plan installing the runner's libraries (${picks[*]})"
  # An upgrade's line names the installed version in brackets straight after the package (every line has an
  # architecture in brackets later): "Inst libfoo1 [1.2-2] (1.2-3 ...)". A removal's line starts "Remv".
  upgrades=$(awk '/^Inst / && $3 ~ /^\[/ {print $2}' <<< "$plan" | tr '\n' ' ')
  removals=$(awk '/^Remv / {print $2}' <<< "$plan" | tr '\n' ' ')
  [[ -z $removals ]] \
    || die "installing the runner's libraries (${picks[*]}) would remove ${removals% }: never done for you; resolve it by hand, then run setup again"
  [[ -z $upgrades ]] \
    || die "installing the runner's libraries (${picks[*]}) would upgrade ${upgrades% }: upgrade those when it suits this host, then run setup again"
  apt-get install -y --no-install-recommends "${picks[@]}"
}
runner_deps
runner_busy() {
  pgrep -u "$RUNNER_USER" -f "$1/bin/Runner.Worker" > /dev/null
}
# The runners' archive, at RUNNER_VERSION: downloaded and checked once, the first time a runner needs it, and every
# runner unpacks that one. So a download that fails stops setup before any runner has been stopped, and every runner
# is as it was, running. Removed after the runners' loop below; one a setup that stopped partway left, at any
# version, goes with the next download.
RUNNER_ARCHIVE=$RUNNER_HOME/.actions-runner-$RUNNER_VERSION.tgz
archive_ready=
runner_archive() {
  [[ -z $archive_ready ]] || return 0
  as_runner "rm -f '$RUNNER_HOME'/.actions-runner-*.tgz \
    && curl -fsSL -o '$RUNNER_ARCHIVE' https://github.com/actions/runner/releases/download/v$RUNNER_VERSION/actions-runner-linux-x64-$RUNNER_VERSION.tar.gz \
    && echo '$RUNNER_SHA256  $RUNNER_ARCHIVE' | sha256sum -c -" \
    || { as_runner "rm -f '$RUNNER_ARCHIVE'" || true; die "couldn't download actions/runner v$RUNNER_VERSION (above): every runner is as it was"; }
  archive_ready=1
}
# Runner $1 in $2 (work folder $3), at RUNNER_VERSION. Runners never update themselves (--disableupdate), so a
# RUNNER_VERSION bump reaches them here. An installed runner at another version is stopped once the archive is in
# hand, unless it's running a job (looked at again then, since a download takes a while), and the new one unpacked
# over it (its registration files aren't in the archive); the restart below starts it. Stopped first, so no job
# starts on a half-unpacked runner.
runner_install() {
  local i=$1 dir=$2 work=$3 installed='' upgrade=''
  if [[ -x $dir/config.sh ]]; then
    installed=$(as_runner "'$dir/bin/Runner.Listener' --version 2>/dev/null" | tr -d '[:space:]') || installed=
    [[ $installed != "$RUNNER_VERSION" ]] || return 0
    if runner_busy "$dir"; then
      echo "Runner $i is at ${installed:-an unknown version} and running a job: not upgraded to $RUNNER_VERSION. Re-run setup when it's idle."
      return 0
    fi
    upgrade=1
  fi
  runner_archive
  if [[ -n $upgrade ]]; then
    if runner_busy "$dir"; then
      echo "Runner $i took a job meanwhile: not upgraded to $RUNNER_VERSION. Re-run setup when it's idle."
      return 0
    fi
    echo "Runner $i: ${installed:-an unknown version} -> $RUNNER_VERSION"
    systemctl stop "$RUNNER_UNIT@$i.service" 2> /dev/null || true
  fi
  as_runner "mkdir -p '$dir' '$work' && cd '$dir' && tar xzf '$RUNNER_ARCHIVE'"
}
for i in $(seq "$RUNNER_COUNT"); do
  dir=$(runner_dir "$i"); work=$(runner_work "$i"); name=$(runner_name "$i"); labels=$(runner_labels "$i")
  runner_install "$i" "$dir" "$work"
  if [[ ! -f $dir/.runner ]]; then
    if [[ -n $token ]]; then
      as_runner "cd '$dir' && ./config.sh --unattended --replace \
        --url '$RUNNER_URL' --token '$token' --runnergroup '$RUNNER_GROUP' \
        --name '$name' --labels '$labels' --work '$work' --disableupdate"
    else
      echo "No registration token at $TOKEN_FILE: runner $i installed but NOT registered. Re-run with the token file."
    fi
  fi
  record_labels "$i"
  # Never self-update: runners stay at RUNNER_VERSION, whose checksum this script verifies; z-sdlc bumps it
  # within 30 days of each actions/runner release (GitHub stops sending jobs to older runners), and a run of
  # this setup installs it (above). A runner registered before this setting gets it in its settings file.
  if [[ -f $dir/.runner ]]; then
    as_runner "python3 -I -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p, encoding=\"utf-8-sig\")); d[\"disableUpdate\"]=True; json.dump(d, open(p, \"w\"), indent=2)' '$dir/.runner'"
  fi
  # Runner environment: talk to the rootless daemon; refuse any job without a container (F4); on the CI tier, the
  # job-started hook (step 6).
  as_runner "cd '$dir' && touch .env && sed -i '/^\(DOCKER_HOST\|XDG_RUNTIME_DIR\|ACTIONS_RUNNER_REQUIRE_JOB_CONTAINER\|ACTIONS_RUNNER_HOOK_JOB_STARTED\)=/d' .env \
    && printf '%s\n' 'DOCKER_HOST=unix:///run/user/$RUID/docker.sock' 'XDG_RUNTIME_DIR=/run/user/$RUID' 'ACTIONS_RUNNER_REQUIRE_JOB_CONTAINER=true' ${CI_HOOK:+'ACTIONS_RUNNER_HOOK_JOB_STARTED=$CI_HOOK'} >> .env \
    && cp -f bin/runsvc.sh ./runsvc.sh && chmod 755 runsvc.sh"
done
[[ -z $archive_ready ]] || as_runner "rm -f '$RUNNER_ARCHIVE'"
# The token is spent (or was never needed): it goes.
if [[ -n $TOKEN_FILE ]]; then rm -f "$TOKEN_FILE"; fi

log "8/8 systemd services $RUNNER_UNIT@1..$RUNNER_COUNT"
# One template; the instance number picks the runner directory.
cat > "/etc/systemd/system/$RUNNER_UNIT@.service" <<EOF
[Unit]
Description=GitHub Actions runner %i for the factory ($TIER tier)
Requires=$FW_UNIT.service user@$RUID.service
After=network-online.target $FW_UNIT.service user@$RUID.service
Wants=network-online.target

[Service]
User=$RUNNER_USER
WorkingDirectory=$RUNNER_HOME/actions-runner-%i
ExecStart=$RUNNER_HOME/actions-runner-%i/runsvc.sh
Environment=XDG_RUNTIME_DIR=/run/user/$RUID
NoNewPrivileges=yes
PrivateTmp=yes
MemoryMax=2G
TasksMax=512
KillMode=process
KillSignal=SIGTERM
TimeoutStopSec=5min

[Install]
WantedBy=multi-user.target
EOF
# The first organization's strict runner 1 lives in the original directory: point the template's path at it.
if legacy_first 1 && [[ ! -e $RUNNER_HOME/actions-runner-1 ]]; then ln -s actions-runner "$RUNNER_HOME/actions-runner-1"; fi
# An earlier version's single-runner unit is replaced by factory-runner@1, unless it is running a job:
# then it is left alone this time (the other instances still start) and a later run migrates it.
keep_old=
if legacy_first 1 && [[ -f /etc/systemd/system/factory-runner.service ]]; then
  if pgrep -u "$RUNNER_USER" -f "$(runner_dir 1)/bin/Runner.Worker" >/dev/null; then
    keep_old=1
    echo "The old factory-runner.service is running a job: left as runner 1 for now. Re-run setup when it is idle."
  else
    systemctl disable --now factory-runner.service >/dev/null 2>&1 || true
    rm -f /etc/systemd/system/factory-runner.service
  fi
fi
systemctl daemon-reload
for i in $(seq "$RUNNER_COUNT"); do
  dir=$(runner_dir "$i")
  if ((i == 1)) && [[ -n $keep_old ]]; then continue; fi
  if [[ ! -f $dir/.runner ]]; then
    echo "$RUNNER_UNIT@$i written but not started (runner $i not registered yet)."
    continue
  fi
  systemctl enable "$RUNNER_UNIT@$i.service" >/dev/null
  # Restart picks up unit edits, but never kill a running job (a cancelled job posts no comment).
  if pgrep -u "$RUNNER_USER" -f "$dir/bin/Runner.Worker" >/dev/null; then
    echo "Runner $i is running a job: $RUNNER_UNIT@$i NOT restarted. Re-run setup when idle."
  else
    systemctl restart "$RUNNER_UNIT@$i.service"
  fi
done
systemctl --no-pager --lines=0 status "$RUNNER_UNIT@*" | grep -E '●|Active:' || true

log "done"
nft list table inet "$NFT_TABLE" | grep counter || true
echo "Enforced limits (kernel):"
for f in memory.high memory.max cpu.max pids.max; do
  printf '  user-%s.slice %-12s %s\n' "$RUID" "$f" "$(cat "/sys/fs/cgroup/user.slice/user-$RUID.slice/$f" 2>/dev/null || echo n/a)"
done
for i in $(seq "$RUNNER_COUNT"); do
  for f in memory.max pids.max; do
    printf '  %s@%s %-12s %s\n' "$RUNNER_UNIT" "$i" "$f" \
      "$(cat "/sys/fs/cgroup/system.slice/system-${RUNNER_UNIT//-/\\x2d}.slice/$RUNNER_UNIT@$i.service/$f" 2>/dev/null || echo n/a)"
  done
done
