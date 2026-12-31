#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
dc=(docker compose -f deploy/compose.yml -f deploy/compose.public.yml)
"${dc[@]}" ps --format json | python3 -c '
import json,sys
rows=[json.loads(line) for line in sys.stdin if line.strip()]
if rows and isinstance(rows[0], list): rows=rows[0]
healthy={r["Service"] for r in rows if r["State"]=="running" and r["Health"]=="healthy"}
required=set("mysql redis redis-stack rabbitmq elasticsearch nacos auth blog media search-index agent excel gateway web video-ai".split())
print("healthy",len(healthy),"missing",sorted(required-healthy))
sys.exit(bool(required-healthy))'
"${dc[@]}" exec -T agent python -c 'import aio_pika;print("aio-pika",aio_pika.__version__)'
"${dc[@]}" exec -T rabbitmq rabbitmqctl -q list_queues name consumers messages_ready messages_unacknowledged |
    awk '$1=="easyjob.agent.favorites.changed.v1"{print "favorites consumers, ready, unacked:",$2,$3,$4; ok=$2>0} END{exit !ok}'
"${dc[@]}" exec -T mysql sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql --protocol=socket -uroot -Nse "SHOW GLOBAL STATUS LIKE \"Aborted_connects\"; SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=\"easyjob\""'
bash deploy/ops/public-check.sh
