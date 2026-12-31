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
url=${EASYJOB_PUBLIC_ORIGIN:-https://easyjob.xiaoyanga.xyz}
curl -fsS --max-time 12 "$url/health" | grep -q ok
curl -fsS --max-time 15 "$url/api/media/videos?page=1&size=1" | python3 -c 'import json,sys; d=json.load(sys.stdin); print("video feed",d.get("code"));sys.exit(not isinstance(d.get("data"),dict))'
echo 'Public checks passed'
