#!/usr/bin/env bash
# Start throwaway Postgres 16 and Redis 7 for a stage that runs the test suite, on the job
# container's loopback (127.0.0.1:5432 and :6379), plus Unix sockets under <dir> for this script.
# Sandboxed Bash reaches the loopback ports through with-test-services, which forwards them over the
# sandbox's HTTP proxy (the sandbox blocks Unix sockets and has a loopback of its own).
# Run as root before the agent starts (copied out of the workspace first, like every check);
# each server runs as its own user. Prints the settings, for the project's env file (agent_job.sh services).
# The servers run outside the sandbox with open network access, so the agent must not be able to
# make them run code: the only Postgres login is the project's (<database>, also its role), which can
# create databases but isn't a superuser (a superuser can run shell commands with COPY ... TO PROGRAM); Redis denies the commands
# that run code, change its config or open connections (MIGRATE, REPLICAOF). Both start with an
# empty environment, so they never hold the step's tokens. Before it returns, the script
# connects once to what it started. The data is disposable: no fsync, gone with the container.
# Usage: test-services.sh <socket-dir> <database>
set -euo pipefail

dir=$1 db=$2
[[ $db =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "test-services: bad database name $db" >&2; exit 1; }
pgbin=/usr/lib/postgresql/16/bin
data=/var/lib/postgresql/factory
# Each server process gets only these variables.
as() { local user=$1; shift; env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 runuser -u "$user" -- "$@"; }

install -d -m 755 "$dir"
install -d -m 755 -o postgres -g postgres "$dir/pg" "$data"
chmod 700 "$data"
install -d -m 755 -o redis -g redis "$dir/redis"

as postgres "$pgbin/initdb" -D "$data" -U postgres --auth-local=peer --auth-host=reject > /dev/null
as postgres "$pgbin/pg_ctl" -D "$data" -l "$data/server.log" -w start \
  -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories='$dir/pg' -c fsync=off -c full_page_writes=off" > /dev/null
# pytest-django creates test_<database>, so the role needs CREATEDB; no migration needs a superuser.
as postgres psql -q -h "$dir/pg" -U postgres -d postgres \
  -c "CREATE ROLE $db LOGIN CREATEDB" -c "CREATE DATABASE $db OWNER $db"
# From here on only the project's role can log in (trust: the socket is the boundary); postgres is refused.
printf 'local all %s trust\nhost all %s 127.0.0.1/32 trust\nlocal all all reject\nhost all all all reject\n' "$db" "$db" \
  > "$data/pg_hba.conf"
as postgres "$pgbin/pg_ctl" -D "$data" reload > /dev/null

as redis redis-server --bind 127.0.0.1 --port 6379 --unixsocket "$dir/redis/redis.sock" --unixsocketperm 777 \
  --save '' --appendonly no --dir /tmp --daemonize yes --logfile /tmp/factory-redis.log \
  --enable-module-command no --enable-debug-command no --enable-protected-configs no \
  --set-proc-title no --sanitize-dump-payload yes \
  --user default on nopass '~*' '&*' +@all -migrate -replicaof -slaveof -module -config -debug -acl \
    -monitor -sync -psync -failover -cluster -shutdown -save -bgsave -bgrewriteaof -restore -restore-asking -function
for _ in $(seq 50); do [ -S "$dir/redis/redis.sock" ] && break; sleep 0.1; done
[ -S "$dir/redis/redis.sock" ] || { echo "redis did not start" >&2; exit 1; }

# One connection to each, as the project's tests make it.
fail() { echo "test-services: $1" >&2; exit 1; }
[ "$(psql -h 127.0.0.1 -U "$db" -d "$db" -tAc 'select 1')" = 1 ] || fail "$db can't log in over TCP"
[ "$(redis-cli -h 127.0.0.1 -p 6379 ping)" = PONG ] || fail "redis does not answer over TCP"

cat <<ENV
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
POSTGRES_DB=$db
POSTGRES_USER=$db
POSTGRES_PASSWORD=unused-trust-auth
REDIS_URL=redis://127.0.0.1:6379/0
DJANGO_SECRET_KEY=factory-only-not-a-secret
ENV
