#!/usr/bin/env bash
# Verify the expected containers themselves, not just another healthy peer.
set -euo pipefail
cd "$(dirname "$0")/../.."
ips=()
for id in "$@"; do
    docker exec "$id" curl -fsS --max-time 5 http://localhost:8085/health >/dev/null
    ips+=("$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$id")")
done
docker compose -f deploy/compose.yml -f deploy/compose.public.yml exec -T agent python - "${ips[@]}" <<'PY'
import asyncio, os, sys
from app.rpc.nacos_discovery import NacosNamingService, naming_config, query_instances

async def check():
    client = await NacosNamingService.create_naming_service(naming_config())
    try:
        peers = await query_instances(client, "easyjob-media", os.getenv("EASYJOB_NACOS_GROUP", "EASYJOB"))
        ips = {p.ip for p in peers if p.port == 8085}
        print("Healthy media instances in Nacos:", len(ips))
        if not sys.argv[1:] or not all(ips.intersection(arg.split()) for arg in sys.argv[1:]):
            raise SystemExit("Media instance not ready in Nacos")
    finally:
        await client.shutdown()

asyncio.run(asyncio.wait_for(check(), 15))
PY
# Allow two gateway discovery refresh intervals before retiring a replica.
sleep 11
bash deploy/ops/public-check.sh
