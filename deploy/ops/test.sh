#!/usr/bin/env bash
# Safe smoke checks on a developer machine or CI with a Docker daemon.
set -euo pipefail
cd "$(dirname "$0")/../.."
dir=$(mktemp -d)
id=
cleanup() {
    if [[ -n "$id" ]]; then docker stop -t 10 "$id" >/dev/null; fi
    rm -rf "$dir"
}
trap cleanup EXIT
for f in deploy/ops/*.sh; do bash -n "$f"; done
cat > "$dir/curl" <<'SH'
#!/bin/sh
if ! test -f "$STATE"; then touch "$STATE"; exit 1; fi
SH
chmod +x "$dir/curl"
STATE="$dir/retried" PATH="$dir:$PATH" sh deploy/ops/wait-ready.sh http://dependency.invalid/health test -f "$dir/retried"
id=$(docker run --rm -d --network none -e MYSQL_ROOT_PASSWORD=local-check-only -e MYSQL_DATABASE=easyjob mysql:8.4)
probe=$(docker compose -f deploy/compose.yml config --format json | python3 -c 'import json,sys;print(json.load(sys.stdin)["services"]["mysql"]["healthcheck"]["test"][1].replace("$$","$"))')
for i in {1..60}; do
    if docker exec "$id" sh -c "$probe" >/dev/null 2>&1 && docker exec "$id" sh -c 'test "$(cat /proc/1/comm)" = mysqld'; then break; fi
    sleep 1
done
docker exec "$id" sh -c "$probe"
if docker exec -e MYSQL_ROOT_PASSWORD=wrong "$id" sh -c "$probe"; then exit 1; fi
docker exec "$id" sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot easyjob -e "CREATE TABLE sample(id INT PRIMARY KEY); INSERT INTO sample VALUES(100); CREATE DEFINER=CURRENT_USER VIEW sample_view AS SELECT id FROM sample"'
EJ_MYSQL="$id" EJ_BACKUP_DIR="$dir/backups" bash deploy/ops/backup.sh sql-only
bash deploy/ops/restore-check.sh "$dir"/backups/ej-*
echo bad >> "$dir"/backups/ej-*/easyjob.sql.gz
if bash deploy/ops/restore-check.sh "$dir"/backups/ej-*; then exit 1; fi
echo 'Readiness, SQL credentials, backup, restore and corruption rejection passed'
