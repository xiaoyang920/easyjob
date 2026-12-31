#!/bin/sh
# Compose dependencies do not run again when dockerd restarts the host.
set -eu
dep=$1
shift
delay=1
until curl -fsS --connect-timeout 2 --max-time 5 "$dep" >/dev/null 2>&1; do
    echo "Waiting for $dep (retry in ${delay}s)" >&2
    sleep "$delay"
    if [ "$delay" -lt 16 ]; then delay=$((delay * 2)); fi
done
exec "$@"
