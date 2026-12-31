#!/usr/bin/env bash
# Exercise the production release ordering without a registry or daemon.
set -euo pipefail
cd "$(dirname "$0")/../.."
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
export HOME=$dir PATH="$dir:$PATH" TRACE=$dir/calls
mkdir -p "$dir/deploy/ops"
cp deploy/ops/release.sh "$dir/deploy/ops/"
cd "$dir"
cat >deploy/ops/media-ready.sh <<'SH'
echo "ready $*" >>"$TRACE"
if [[ $CASE == unavailable ]]; then exit 1; fi
SH
echo 'echo checked >>"$TRACE"' >deploy/ops/check.sh
cat >docker <<'SH'
#!/bin/bash
echo "$*" >>"$TRACE"
case "$*" in
    'compose '*" ps -q media") echo primary;;
    'compose '*" run "*) echo bridge;;
    'compose '*" up "*)
        if [[ $CASE == rollback && ! -e "$TRACE.attempt" ]]; then touch "$TRACE.attempt"; exit 1; fi;;
    'image inspect '*'org.opencontainers.image.revision'*) echo abc;;
    'image inspect '*) echo original;;
    'inspect '*'Config.Image'*) echo media-tag;;
    'inspect '*'State.Running'*) echo true;;
    'inspect '*) echo original;;
esac
SH
printf '#!/bin/sh\necho abc\n' >git
printf '#!/bin/sh\nexit 0\n' >flock
cp flock awk
chmod +x git awk flock docker
for CASE in success unavailable rollback; do
    export CASE
    : >"$TRACE"
    result=0
    bash deploy/ops/release.sh media || result=$?
    grep -q '^ready primary bridge' "$TRACE"
    grep -q '^stop -t 45 bridge' "$TRACE"
    case "$CASE" in
        success) [[ $result == 0 && $(tail -1 "$TRACE") == checked ]];;
        unavailable) [[ $result != 0 ]] && ! grep -q ' up ' "$TRACE" || exit 1;;
        rollback) [[ $result != 0 && $(grep -c ' up ' "$TRACE") == 2 ]]
            grep -q '^tag original media-tag' "$TRACE";;
    esac
done
echo "Media readiness gates, rollback and cleanup passed"
