#!/usr/bin/env bash
set -euo pipefail
url=${EASYJOB_PUBLIC_ORIGIN:-https://easyjob.xiaoyanga.xyz}
curl -fsS --max-time 8 "$url/health" | grep -qx ok
for path in media/videos recommendation/feed; do
    curl -fsS --max-time 10 "$url/api/$path?page=1&size=1" | python3 -c '
import json,sys
d=json.load(sys.stdin)
print(sys.argv[1],d.get("code"))
sys.exit(not (str(d.get("code"))=="200" and isinstance((d.get("data") or {}).get("items"),list)))' "$path"
done
echo 'Public checks passed'
