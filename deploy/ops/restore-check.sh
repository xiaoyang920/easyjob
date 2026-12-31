#!/usr/bin/env bash
# Restore only into a fresh, disposable MySQL with no network or production mounts.
set -euo pipefail
cd "${1:?Specify a verified SQL backup directory}"
[[ $(cat SHA256SUMS) =~ ^[a-f0-9]{64}[[:space:]]+easyjob\.sql\.gz$ ]]
sha256sum -c SHA256SUMS
# The original dump contains DEFINER clauses. Only the isolated MySQL receives
# this disposable identity. No production password, socket or volume is shared.
export MYSQL_ROOT_PASSWORD=$(python3 -c 'import secrets;print(secrets.token_hex(24))')
id=$(docker run --rm -d --network none --tmpfs /var/lib/mysql:rw,size=768m --memory=1100m -e MYSQL_ROOT_PASSWORD -e MYSQL_ROOT_HOST=localhost mysql:8.4 --event-scheduler=OFF --innodb-buffer-pool-size=64M)
trap 'docker stop -t 10 "$id" >/dev/null' EXIT
sql() { docker exec -i "$id" sh -ec 'test "$(cat /proc/1/comm)" = mysqld && MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql --protocol=socket -uroot -N "$@"' sh "$@"; }
for i in {1..90}; do
    if sql -e 'SELECT 1' >/dev/null 2>&1; then break; fi
    sleep 1
done
sql -e "SELECT 1" >/dev/null
gzip -dc easyjob.sql.gz | sql
tables=$(sql -e 'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema="easyjob"')
[[ $tables -gt 0 ]]
echo "Restored $tables tables in isolated MySQL"
