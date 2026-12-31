#!/usr/bin/env bash
# Update selected stateless services only, using images built from this checkout.
set -euo pipefail
cd "$(dirname "$0")/../.."
sha=$(git rev-parse --verify "${EJ_IMAGE_REV:-HEAD}^{commit}")
git merge-base --is-ancestor "$sha" HEAD
# Permit a previous build only when the delta is solely operational scripts.
git diff --quiet "$sha" HEAD -- . ':(exclude)deploy/ops/**' || {
    echo "Image revision differs outside deploy/ops" >&2; exit 1;
}
git diff --quiet HEAD -- || { echo "Tracked files differ from HEAD" >&2; exit 1; }
dc=(docker compose -f deploy/compose.yml -f deploy/compose.public.yml)
"${dc[@]}" config -q
exec 8>"$HOME/.easyjob-release.lock"
flock -n 8 || exit 1
(( $# )) || { echo 'Specify services in deployment order' >&2; exit 2; }
bridge=
stop_bridge() {
    if [[ -n "$bridge" ]]; then
        docker stop -t 45 "$bridge" >/dev/null
        bridge=
    fi
}
start_bridge() {
    # A single host needs headroom for one more JVM and the system.
    awk '/MemAvailable:/ {ok=$2>=1835008} END {exit !ok}' /proc/meminfo ||
        { echo "Insufficient headroom for a second media instance" >&2; exit 1; }
    [[ $(docker image inspect -f '{{.Id}}' "$tag") == "$old" ]]
    bridge=$("${dc[@]}" run --no-deps --rm -d --name easyjob-media-release media)
    trap stop_bridge EXIT
    for _ in {1..75}; do
        [[ $(docker inspect -f '{{.State.Running}}' "$bridge") == true ]] || exit 1
        if docker exec "$bridge" curl -fsS --max-time 3 http://localhost:8085/health >/dev/null 2>&1; then
            bash deploy/ops/media-ready.sh "$cid" "$bridge"
            return
        fi
        sleep 3
    done
    echo "Media replica never became ready" >&2
    exit 1
}
if [[ $1 == --rehearse-media && $# == 1 ]]; then
    cid=$("${dc[@]}" ps -q media)
    tag=$(docker inspect "$cid" --format '{{.Config.Image}}')
    old=$(docker inspect "$cid" --format '{{.Image}}')
    start_bridge
    stop_bridge
    bash deploy/ops/media-ready.sh "$cid"
    exit 0
fi
up() {
    "${dc[@]}" up -d --no-build --pull never --no-deps --wait --wait-timeout 300 "$1" || return 1
    if [[ $1 == media ]]; then
        bash deploy/ops/media-ready.sh "$("${dc[@]}" ps -q media)" "$bridge" || return 1
    fi
}
for svc in "$@"; do
    case "$svc" in agent|web|auth|blog|gateway|media|search-index|excel|video-ai) ;; *) exit 2;; esac
    ref="ghcr.io/xiaoyang920/easyjob-$svc:$sha"
    docker pull "$ref"
    [[ $(docker image inspect "$ref" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}') == "$sha" ]]
done
for svc in "$@"; do
    cid=$("${dc[@]}" ps -q "$svc")
    tag=$(docker inspect "$cid" --format '{{.Config.Image}}')
    old=$(docker inspect "$cid" --format '{{.Image}}')
    docker tag "$old" "easyjob-rollback-$svc:${sha:0:12}"
    if [[ $svc == media ]]; then start_bridge; fi
    docker tag "ghcr.io/xiaoyang920/easyjob-$svc:$sha" "$tag"
    # Retain the serving replica if both deployment and rollback fail.
    trap - EXIT
    if ! up "$svc"; then
        echo "Restoring previous $svc image" >&2
        docker tag "$old" "$tag"
        up "$svc"
        stop_bridge
        exit 1
    fi
    stop_bridge
done
bash deploy/ops/check.sh
