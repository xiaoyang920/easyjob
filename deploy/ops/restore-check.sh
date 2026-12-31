#!/usr/bin/env bash
# Restore only into a fresh, disposable MySQL with no network or production mounts.
set -euo pipefail
cd "${1:?Specify a verified SQL backup directory}"
[[ $(cat SHA256SUMS) =~ ^[a-f0-9]{64}[[:space:]]+easyjob\.sql\.gz$ ]]
sha256sum -c SHA256SUMS
id=$(docker run --rm -d --network none --tmpfs /var/lib/mysql:rw,size=768m --memory=1100m -e MYSQL_RANDOM_ROOT_PASSWORD=yes -e MYSQL_ONETIME_PASSWORD=no -e MYSQL_DATABASE=easyjob -e MYSQL_USER=restore_check -e MYSQL_PASSWORD=isolated-only mysql:8.4 --event-scheduler=OFF --innodb-buffer-pool-size=64M)
trap 'docker stop -t 10 "$id" >/dev/null' EXIT
sql() { docker exec -i -e MYSQL_PWD=isolated-only "$id" mysql --protocol=tcp -h127.0.0.1 -urestore_check -N "$@"; }
for i in {1..90}; do
    if sql -e 'SELECT 1' >/dev/null 2>&1; then break; fi
    sleep 1
done
gzip -dc easyjob.sql.gz | sql
tables=$(sql -e 'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema="easyjob"')
[[ $tables -gt 0 ]]
echo "Restored $tables tables in isolated MySQL"
