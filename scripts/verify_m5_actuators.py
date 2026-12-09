import json
import re
import sys
from urllib.request import urlopen


def get(url, endpoint):
    with urlopen(url.rstrip('/') + endpoint, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f"Unexpected HTTP status at {url}{endpoint}")
        return json.load(response)


def verify(expected):
    if not re.fullmatch(r"[0-9a-f]{40}", expected):
        raise ValueError("Expected a full Git commit SHA")
    coordinator = "http://127.0.0.1:8000"
    topology = get(coordinator, "/replica-sets")
    groups = topology["replica_sets"]
    active = set(topology["active_shards"])
    pending = set(topology.get("pending_shards", []))
    if not active or active & pending or active | pending != set(groups):
        raise RuntimeError("Topology incomplete")
    nodes = [(coordinator, {"service": "coordinator"})]
    for group in groups.values():
        if len(group) != 3 or sorted(member["role"] for member in group) != ["follower", "follower", "leader"]:
            raise RuntimeError("Replica set incomplete")
        nodes.extend((member["url"], {"service": "shard", **{key: member[key] for key in ("shard_id", "replica_id", "role")}})
                     for member in group)
    for url, identity in nodes:
        health, ready, version = (get(url, endpoint) for endpoint in ("/health", "/ready", "/version"))
        if health["status"] != "ok" or ready["status"] != "ready":
            raise RuntimeError(f"Unhealthy node: {url}")
        if any(version.get(key) != value for key, value in identity.items()):
            raise RuntimeError(f"Wrong node identity: {url}")
        if version["build_status"] != "known" or version["build_version"] != expected:
            raise RuntimeError(f"Build mismatch: {url}: {version}")
        print(f"PASS {identity.get('replica_id', 'coordinator')} health=ok ready=ready build={expected}")
    print(f"Verified {len(nodes)} nodes")


if __name__ == "__main__":
    verify(sys.argv[1])
