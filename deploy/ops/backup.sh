#!/usr/bin/env bash
# Non-disruptive backups. GCE's existing full disk snapshots cover the other volumes.
set -euo pipefail
umask 077
dir=${EJ_BACKUP_DIR:-"$HOME/.local/state/easyjob/backups"}
mkdir -p "$dir"
if [[ ${1:-} != --locked ]]; then
    exec python3 -c 'import fcntl,os,sys
lock = open(sys.argv[1], "a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
os.set_inheritable(lock.fileno(), True)
os.execvp("bash", ["bash", sys.argv[2], "--locked", *sys.argv[3:]])' "$dir/.backup.lock" "$0" "$@"
fi
shift
stamp=$(date -u +ej-%Y%m%d-%H%M%S)
mysql=${EJ_MYSQL:-easyjob-container-mysql-1}
es=${EJ_ES:-easyjob-container-elasticsearch-1}
test "$(df -Pk "$dir" | awk 'END {print $4}')" -gt 3145728 || { echo 'Less than 3 GiB free' >&2; exit 1; }
cd "$dir"
stage=$(mktemp -d .pending-XXXXXXXX)
trap 'rm -f "$stage/easyjob.sql.gz" "$stage/SHA256SUMS"; rmdir "$stage" 2>/dev/null || true' EXIT
docker exec "$mysql" sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysqldump --protocol=socket -uroot --single-transaction --quick --no-tablespaces --routines --triggers --events --hex-blob --set-gtid-purged=OFF --databases easyjob' | gzip -1 > "$stage/easyjob.sql.gz"
gzip -t "$stage/easyjob.sql.gz"
gzip -dc "$stage/easyjob.sql.gz" | grep 'CREATE TABLE ' >/dev/null
(cd "$stage" && sha256sum easyjob.sql.gz > SHA256SUMS && sha256sum -c SHA256SUMS)
mv "$stage" "$stamp"
trap - EXIT
echo "SQL verified $stamp"
# Never delete unrelated directories, previous manual backups or GCE snapshots.
rotate_sql() {
    local d
    for d in ej-????????-??????; do
        [[ $d =~ ^ej-[0-9]{8}-[0-9]{6}$ && -f $d/SHA256SUMS && ! -L $d ]] || continue
        if [[ -n $(find "$d" -maxdepth 0 -mtime +6 -print) ]]; then
            rm -f "$d/easyjob.sql.gz" "$d/SHA256SUMS"
            rmdir "$d"
        fi
    done
}
rotate_sql
if [[ ${1:-} == sql-only ]]; then exit 0; fi
request() {
    docker exec "$es" sh -ec '
        method=$1; path=$2; data=$3
        set --
        if [ -n "${ELASTIC_PASSWORD:-}" ]; then set -- -u "elastic:$ELASTIC_PASSWORD"; fi
        if [ -n "$data" ]; then set -- "$@" -H "Content-Type: application/json" -d "$data"; fi
        exec curl -fsS --max-time 900 "$@" -X "$method" "http://localhost:9200/_snapshot/easyjob-daily$path"
    ' sh "$1" "$2" "${3:-}"
}
request PUT '' '{"type":"fs","settings":{"location":"/snapshots/easyjob-daily","compress":true}}' | grep -q '"acknowledged":true'
request PUT "/$stamp?wait_for_completion=true" '{"include_global_state":false,"indices":"*","feature_states":["none"]}' |
    python3 -c 'import json, sys; s=json.load(sys.stdin)["snapshot"]; sys.exit(0 if s["state"]=="SUCCESS" and s["shards"]["successful"]>0 else 1)'
echo "ES verified $stamp"
old=$(request GET '/_all?verbose=false' | python3 -c 'import json,re,sys
names=sorted(s["snapshot"] for s in json.load(sys.stdin)["snapshots"] if re.fullmatch(r"ej-[0-9]{8}-[0-9]{6}",s["snapshot"]))
print(" ".join(names[:-7]))')
for name in $old; do request DELETE "/$name" >/dev/null; done
