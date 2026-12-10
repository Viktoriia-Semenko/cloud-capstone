#!/usr/bin/env bash

set -euo pipefail
revision="${1:?Expected build SHA}"
count="${2:-2}"
[[ "$revision" =~ ^[0-9a-f]{40}$ && "$count" =~ ^[23]$ ]] || exit 2

for attempt in {1..30}; do
  if curl -fsS --max-time 3 http://127.0.0.1:8080/ready >/dev/null && \
     docker compose exec -T coordinator python - "$revision" < scripts/verify_m5_actuators.py && \
     curl -fsS --max-time 3 http://127.0.0.1:9093/-/ready >/dev/null && \
     curl -fsS --max-time 3 http://127.0.0.1:3000/api/health >/dev/null && \
     python3 - "$count" <<'PY'
import json, sys, urllib.request
n = int(sys.argv[1])
def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.load(r)
t = get('http://127.0.0.1:8080/shards/topology')
assert t['active_shards'] == [f'shard-{i}' for i in range(1, n+1)], t
p = get('http://127.0.0.1:9090/api/v1/targets')['data']['activeTargets']
nodes = {'coordinator'} | {f'shard-{i}{s}' for i in range(1, n+1) for s in ('', '-follower-1', '-follower-2')}
assert len(p) == len(nodes) and {x['labels']['node'] for x in p} == nodes and all(x['health'] == 'up' for x in p), 'waiting for current healthy scrape targets'
print(f'PASS: {len(nodes)}/{len(nodes)} active monitoring targets')
PY
  then
    status=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{"shard_id":"shard-3","action":"add"}' http://127.0.0.1:8080/shards/migrations)
    [[ "$status" == 403 ]] || { echo "Unexpected unauthorised migration status: $status"; exit 1; }
    echo 'PASS: migration without token rejected'
    exit 0
  fi
  sleep 5
done
echo 'Deployment smoke check timed out' >&2
exit 1
