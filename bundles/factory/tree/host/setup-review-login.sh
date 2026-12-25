#!/usr/bin/env bash
# The external review's ChatGPT sign-in (process/factory.md § The external review): installs review_login.py, which keeps
# one login renewed and leaves each runner's jobs a current token, on a systemd timer.
# Run as root on the runner host, from a checkout no agent session can write:
#   sudo bash setup-review-login.sh [<login.json>] [<instance>]
# <login.json> is what review_sign_in.py saved on the computer with the browser, copied here: it's imported, then
# deleted. Without one, the login already here stays. It serves this organization's strict and planning runners. On a host
# shared by several, every organization after the first gives its RUNNER_INSTANCE (host.conf) as <instance>, and has a
# login, a timer and runners apart from the others'. Idempotent.
set -euo pipefail
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $(id -u) == 0 ]] || die "run as root"
login= instance=
for a in "$@"; do
  case $a in *.json) login=$a ;; *) instance=$a ;; esac
done
(( $# <= 2 )) && [[ $instance =~ ^([a-z0-9]+(-[a-z0-9]+)*)?$ ]] || die "usage: setup-review-login.sh [<login.json>] [<instance>]"
[[ -z $login || ( -f $login && ! -L $login ) ]] || die "no file $login"
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
name=factory-review-login${instance:+-$instance}
dir=/etc/factory-review${instance:+-$instance}

homes=() runners=()
for u in factory-runner factory-planner; do
  u+=${instance:+-$instance}
  home=$(getent passwd "$u" | cut -d: -f6) || home=
  if [[ -n $home && -d $home ]]; then homes+=("$home"); runners+=("$u" "$home"); fi
done
(( ${#homes[@]} )) || die "no strict or planning runner${instance:+ of $instance} is set up on this host: run setup.sh first"

install -d -m 755 /usr/local/lib/factory-review
install -m 644 -o root -g root "$here/review_login.py" /usr/local/lib/factory-review/review_login.py
install -d -m 700 -o root -g root "$dir"
python3 -I -c 'import json, sys; a = sys.argv[1:]; print(json.dumps({"login": a[0] + "/login.json",
  "runners": [{"user": u, "home": h} for u, h in zip(a[1::2], a[2::2])]}, indent=2))' "$dir" "${runners[@]}" > "$dir/config.json.new"
chmod 600 "$dir/config.json.new"; mv -f "$dir/config.json.new" "$dir/config.json"

cat > "/etc/systemd/system/$name.service" <<EOF
[Unit]
Description=Keep the factory's external review signed in to ChatGPT${instance:+ ($instance)}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/lib/factory-review/review_login.py renew $dir/config.json
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=$dir ${homes[*]}
PrivateTmp=yes
EOF
cat > "/etc/systemd/system/$name.timer" <<EOF
[Unit]
Description=Keep the factory's external review signed in to ChatGPT${instance:+ ($instance)}, every minute

[Timer]
OnBootSec=30s
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
if [[ -n $login ]]; then
  python3 -I /usr/local/lib/factory-review/review_login.py import "$dir/config.json" < "$login" \
    || die "the sign-in wasn't imported; $login is still there"
  shred -u "$login" 2> /dev/null || rm -f "$login"
fi
python3 -I /usr/local/lib/factory-review/review_login.py renew "$dir/config.json" \
  && echo "Signed in." || echo "Not signed in yet (above says why): the timer keeps trying."
systemctl enable --now "$name.timer"
echo "Installed. Check it: systemctl status $name.service; journalctl -u $name"
if [[ -n $login ]]; then echo "On the computer you signed in on, run: python3 review_sign_in.py --moved. From here on, only this host renews it."; fi
