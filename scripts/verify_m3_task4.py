import argparse
import json
import os
import time

import httpx

from coordinator.hash_ring import ConsistentHashRing


COORDINATOR = os.getenv("TASK4_COORDINATOR_URL", "http://127.0.0.1:8000")
REPLICAS = json.loads(os.getenv("TASK4_REPLICA_URLS", "null")) or {
    "leader": "http://shard-1:8001",
    "follower-1": "http://shard-1-follower-1:8001",
    "follower-2": "http://shard-1-follower-2:8001",
}


def request(client, method, url, status, **kwargs):
    response = client.request(method, url, **kwargs)
    assert response.status_code == status, (
        f"{method} {url}: expected {status}, got {response.status_code}: {response.text}"
    )
    return response


def key_for_shard(table):
    ring = ConsistentHashRing(virtual_nodes=100)
    ring.add_shard("shard-1")
    ring.add_shard("shard-2")

    return next(str(n) for n in range(1000) if ring.get_shard(table, str(n)) == "shard-1")


def offset(client, role):
    url = REPLICAS[role] + "/internal/replication/status"
    return request(client, "GET", url, 200).json()["last_offset"]


def wait_for_followers(client, roles):
    target = offset(client, "leader")
    deadline = time.monotonic() + 35

    while time.monotonic() < deadline:
        try:
            if all(offset(client, role) == target for role in roles):
                return target
        except (httpx.RequestError, AssertionError):
            pass

        time.sleep(0.2)

    raise AssertionError("Followers did not catch up")


def before(client, table, key, writes, reads):
    request(
        client, "POST", COORDINATOR + "/tables", 201,
        json={"name": table, "partition_key": "id"},
    )
    path = f"{COORDINATOR}/tables/{table}/records"
    request(client, "POST", path, 201, json={"key": key, "value": {"n": 1}})
    target = offset(client, "leader")

    if writes > 1:
        durable = sum(offset(client, role) >= target for role in ("follower-1", "follower-2"))
        assert durable >= writes - 1

    result = request(client, "GET", path + "/" + key, 200)
    assert result.json() == {"key": key, "value": {"n": 1}}
    assert len(result.headers["X-Quorum-Replicas"].split(",")) == reads
    print(
        f"PASS W={writes}, R={reads}: successful write and strict read; "
        f"version {result.headers['X-Record-Version']}"
    )
    print(f"Read repair reported: {result.headers.get('X-Repaired-Replicas') or 'none needed'}")
    wait_for_followers(client, ("follower-1", "follower-2"))


def outage(client, table, key, writes, reads):
    path = f"{COORDINATOR}/tables/{table}/records/{key}"

    try:
        client.get(REPLICAS["follower-1"] + "/health").raise_for_status()
    except httpx.RequestError:
        pass
    else:
        raise AssertionError("Stop shard-1-follower-1 before this phase")

    result = request(client, "PUT", path, 503 if writes == 3 else 200, json={"value": {"n": 2}})

    if writes == 3:
        assert "may already be stored" in result.json()["detail"]
        print("PASS W=3: write rejected as unsuccessful; local mutation may persist")
    else:
        print(f"PASS W={writes}: write succeeds with one follower offline")

    wait_for_followers(client, ("follower-2",))
    result = request(client, "GET", path, 503 if reads == 3 else 200)

    if reads != 3:
        assert result.json()["value"] == {"n": 2}
        assert len(result.headers["X-Quorum-Replicas"].split(",")) == reads

    print(f"PASS R={reads}: strict read returns HTTP {result.status_code}")
    result = request(client, "GET", path, 200, params={"consistency": "eventual"})
    assert result.json()["value"] == {"n": 2}
    print("PASS eventual read remains available (not a strict quorum guarantee)")


def after(client, table, key, writes, reads):
    path = f"{COORDINATOR}/tables/{table}/records/{key}"
    target = wait_for_followers(client, ("follower-1", "follower-2"))
    result = request(client, "GET", path, 200)
    assert result.json()["value"] == {"n": 2}
    assert result.headers["X-Record-Version"] == "2"
    print(f"PASS followers recovered at offset {target}")

    request(client, "DELETE", path, 204)
    result = request(client, "GET", path, 404)
    assert result.headers["X-Record-Version"] == "3"
    result = request(client, "GET", path + "/exists", 200)
    assert result.json() == {"exists": False}
    print("PASS quorum honours tombstones and EXISTS")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("before", "outage", "after"))
    parser.add_argument("--table", required=True)
    args = parser.parse_args()
    phases = {"before": before, "outage": outage, "after": after}

    with httpx.Client(timeout=10, trust_env=False) as client:
        config = request(client, "GET", COORDINATOR + "/quorum", 200).json()
        writes, reads = config["W"], config["R"]
        assert config["N"] == 3 and writes + reads > 3
        phases[args.phase](client, args.table, key_for_shard(args.table), writes, reads)

    print(f"Task 4 {args.phase}: ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
