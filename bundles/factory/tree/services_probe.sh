#!/usr/bin/env bash
# factory-smoke services probe, run as sandboxed agent Bash. FACTORY_SVC_1 is the stand-in service
# (the echo host, $1: factory.json's smoke.echo_host, wired by services.py). Sends it to the echo host, which
# echoes the request headers: the sandbox's proxy must have put slot 1's real value there.
host=${1:?usage: services_probe.sh <echo host>}
curl -sS --max-time 20 "https://$host/headers" -H "X-Svc-One: ${FACTORY_SVC_1:-}"
echo
echo end
