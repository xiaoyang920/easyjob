#!/usr/bin/env bash
# Update selected stateless services only, using images built from this checkout.
set -euo pipefail
cd "$(dirname "$0")/../.."
sha=$(git rev-parse HEAD)
git diff --quiet HEAD -- || { echo "Tracked files differ from HEAD" >&2; exit 1; }
dc=(docker compose -f deploy/compose.yml -f deploy/compose.public.yml)
"${dc[@]}" config -q
exec 8>"$HOME/.easyjob-release.lock"
flock -n 8 || exit 1
(( $# )) || { echo 'Specify services in deployment order' >&2; exit 2; }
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
    docker tag "ghcr.io/xiaoyang920/easyjob-$svc:$sha" "$tag"
    if ! "${dc[@]}" up -d --no-build --pull never --no-deps --wait --wait-timeout 300 "$svc"; then
        echo "Restoring previous $svc image" >&2
        docker tag "$old" "$tag"
        "${dc[@]}" up -d --no-build --no-deps --pull never --wait --wait-timeout 300 "$svc"
        exit 1
    fi
done
