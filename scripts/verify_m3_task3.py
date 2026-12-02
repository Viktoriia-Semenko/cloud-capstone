import argparse
import json
import os
import time
from collections import Counter

import httpx

from coordinator.hash_ring import ConsistentHashRing


COORDINATOR = os.getenv("TASK3_COORDINATOR_URL", "http://127.0.0.1:8000")
REPLICAS = json.loads(os.getenv("TASK3_REPLICA_URLS", "null")) or {
    f"shard-{shard}-{role}": f"http://shard-{shard}{suffix}:{8000 + shard}"
    for shard in (1, 2)
    for role, suffix in (
        ("leader", ""),
        ("follower-1", "-follower-1"),
        ("follower-2", "-follower-2"),
    )
}
OFFLINE = "shard-1-follower-1"


def request(client, method, url, status, **kwargs):
    response = client.request(method, url, **kwargs)

    assert response.status_code == status, (
        f"{method} {url}: expected {status}, "
        f"got {response.status_code}: {response.text}"
    )

    return response


def keys_for_table(table):
    ring = ConsistentHashRing(virtual_nodes=100)
    ring.add_shard("shard-1")
    ring.add_shard("shard-2")
    keys = {"shard-1": [], "shard-2": []}

    for n in range(1000):
        key = str(n)
        keys[ring.get_shard(table, key)].append(key)

        if len(keys["shard-1"]) >= 2 and keys["shard-2"]:
            return {
                "shard-1": keys["shard-1"][:2],
                "shard-2": keys["shard-2"][:1],
            }

    raise RuntimeError("Could not find keys for both shards")


def replica_status(client, replica_id):
    return request(
        client,
        "GET",
        REPLICAS[replica_id] + "/internal/replication/status",
        200,
    ).json()


def record_state(client, replica_id, table, key):
    return request(
        client,
        "GET",
        REPLICAS[replica_id] + f"/internal/tables/{table}/records/{key}/state",
        200,
    ).json()


def wait_for_replica(client, replica_id, table, keys):
    leader = replica_id.split("-follower-")[0] + "-leader"
    deadline = time.monotonic() + 30

    while time.monotonic() < deadline:
        try:
            expected = replica_status(client, leader)["last_offset"]
            actual = replica_status(client, replica_id)

            if actual["last_offset"] == expected and all(
                record_state(client, replica_id, table, key)
                == record_state(client, leader, table, key)
                for key in keys
            ):
                print(f"PASS {replica_id}: caught up at offset {expected}")

                return actual
        except (httpx.RequestError, AssertionError):
            pass

        time.sleep(0.25)

    raise AssertionError(f"{replica_id} did not catch up")


def verify_balancing(client, table, key, expected_ids, value):
    path = f"{COORDINATOR}/tables/{table}/records/{key}"
    counts = Counter()

    for _ in range(6):
        response = request(
            client, "GET", path, 200, params={"consistency": "eventual"}
        )
        assert response.json() == {"key": key, "value": value}
        counts[response.headers["X-Replica-Id"]] += 1

    assert set(counts) == set(expected_ids), counts

    assert set(counts.values()) == {6 // len(expected_ids)}, counts

    print(f"PASS balanced reads: {dict(counts)}")


def before(client, table, keys):
    request(
        client,
        "POST",
        COORDINATOR + "/tables",
        201,
        json={"name": table, "partition_key": "id"},
    )

    for shard, shard_keys in keys.items():
        for key in shard_keys:
            request(
                client,
                "POST",
                f"{COORDINATOR}/tables/{table}/records",
                201,
                json={"key": key, "value": {"n": 1}},
            )

        for suffix in ("follower-1", "follower-2"):
            wait_for_replica(client, f"{shard}-{suffix}", table, shard_keys)

        verify_balancing(
            client,
            table,
            shard_keys[0],
            [f"{shard}-{role}" for role in ("leader", "follower-1", "follower-2")],
            {"n": 1},
        )

    print(f"Offset before stopping {OFFLINE}: {replica_status(client, OFFLINE)['last_offset']}")


def outage(client, table, keys):
    live, gone = keys["shard-1"]
    path = f"{COORDINATOR}/tables/{table}/records"

    try:
        client.get(REPLICAS[OFFLINE] + "/health").raise_for_status()
    except httpx.RequestError:
        pass
    else:
        raise AssertionError(f"Stop {OFFLINE} before running the outage phase")

    request(client, "PUT", f"{path}/{live}", 200, json={"value": {"n": 2}})
    request(client, "DELETE", f"{path}/{gone}", 204)
    wait_for_replica(client, "shard-1-follower-2", table, keys["shard-1"])

    verify_balancing(
        client,
        table,
        live,
        ["shard-1-leader", "shard-1-follower-2"],
        {"n": 2},
    )

    print("PASS writes and reads continue with one follower stopped")


def after(client, table, keys):
    state = wait_for_replica(client, OFFLINE, table, keys["shard-1"])
    live, gone = keys["shard-1"]
    leader_offset = replica_status(client, "shard-1-leader")["last_offset"]

    assert state["startup_offset"] == leader_offset - 2, state
    assert state["last_offset"] == leader_offset, state
    assert record_state(client, OFFLINE, table, live)["value"] == {"n": 2}
    assert record_state(client, OFFLINE, table, gone)["deleted"] is True

    print(
        f"PASS incremental recovery: {state['startup_offset']} -> "
        f"{state['last_offset']} (2 missing events)"
    )

    verify_balancing(
        client,
        table,
        live,
        ["shard-1-leader", "shard-1-follower-1", "shard-1-follower-2"],
        {"n": 2},
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("before", "outage", "after"))
    parser.add_argument("--table", required=True)
    args = parser.parse_args()
    keys = keys_for_table(args.table)
    phases = {"before": before, "outage": outage, "after": after}

    with httpx.Client(timeout=10, trust_env=False) as client:
        phases[args.phase](client, args.table, keys)

    print(f"Task 3 {args.phase}: ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
