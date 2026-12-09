import asyncio

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from coordinator import main as coordinator
from coordinator.quorum import QuorumConfig, read_quorum
from shard import main as shard
from shard.storage import SQLiteStore
from shard.write_quorum import wait_for_write_quorum


MEMBERS = [
    {
        "replica_id": role,
        "role": "leader" if role == "leader" else "follower",
        "url": f"http://{role}",
    }
    for role in ("follower-1", "follower-2", "leader")
]
PATH = "/internal/tables/t/records/a"


def state(version, deleted=False):
    return {
        "key": "a",
        "value": None if deleted else {"n": version},
        "version": version,
        "deleted": deleted,
        "timestamp_ns": version,
        "origin": "shard-1" if version else "",
        "timestamp_legacy": bool(version),
    }


def test_strict_quorum_configuration():
    for writes, reads in ((1, 3), (2, 2), (3, 1)):
        assert QuorumConfig(writes, reads).writes == writes

    for writes, reads in ((1, 1), (1, 2), (2, 1), (0, 3), (4, 1)):
        with pytest.raises(ValueError):
            QuorumConfig(writes, reads)


def test_quorum_selects_newest_and_repairs_stale_follower(monkeypatch):
    repairs = []

    async def get(self, url):
        version = 1 if "follower-1" in url else 2
        return httpx.Response(200, json=state(version), request=httpx.Request("GET", url))

    async def put(self, url, json):
        repairs.append((url, json))
        return httpx.Response(200, json={"repaired": True}, request=httpx.Request("PUT", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    monkeypatch.setattr(httpx.AsyncClient, "put", put)

    newest, headers = asyncio.run(read_quorum(MEMBERS, PATH, "a", 2))

    assert newest.version == 2
    assert headers["X-Quorum-Replicas"] == "follower-1,follower-2"
    assert headers["X-Repaired-Replicas"] == "follower-1"
    assert repairs == [("http://follower-1" + PATH + "/repair", state(2))]


def test_quorum_prefers_tombstone(monkeypatch):
    async def get(self, url):
        payload = state(3, True) if "leader" in url else state(2)
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

    async def put(self, url, json):
        assert json == state(3, True)
        return httpx.Response(200, json={"repaired": True}, request=httpx.Request("PUT", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    monkeypatch.setattr(httpx.AsyncClient, "put", put)

    newest, _ = asyncio.run(read_quorum(MEMBERS, PATH, "a", 3))
    assert newest.deleted is True


def test_quorum_falls_back_to_another_replica(monkeypatch):
    async def get(self, url):
        if "follower-1" in url:
            raise httpx.ConnectError("offline")

        return httpx.Response(200, json=state(2), request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)

    _, headers = asyncio.run(read_quorum(MEMBERS, PATH, "a", 2))
    assert headers["X-Quorum-Replicas"] == "follower-2,leader"

    with pytest.raises(HTTPException) as exc:
        asyncio.run(read_quorum(MEMBERS, PATH, "a", 3))

    assert exc.value.status_code == 503


def test_conflicting_equal_versions_are_rejected(monkeypatch):
    async def get(self, url):
        payload = state(2)
        if "follower-1" in url:
            payload["value"] = {"other": True}

        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", get)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(read_quorum(MEMBERS, PATH, "a", 2))

    assert exc.value.status_code == 502


def test_write_quorum_counts_only_distinct_durable_acks(monkeypatch):
    async def get(self, url):
        return httpx.Response(
            200,
            json={"role": "follower", "replica_id": "same-follower", "last_offset": 5},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    urls = ["http://f1", "http://f2"]

    assert asyncio.run(wait_for_write_quorum(5, "leader", 1, [], 0.1))
    assert asyncio.run(wait_for_write_quorum(5, "leader", 2, urls, 0.1))
    assert not asyncio.run(wait_for_write_quorum(5, "leader", 3, urls, 0.1))
    assert not asyncio.run(wait_for_write_quorum(6, "leader", 2, urls, 0.1))


def test_write_quorum_accepts_two_different_followers(monkeypatch):
    async def get(self, url):
        return httpx.Response(
            200,
            json={"role": "follower", "replica_id": url, "last_offset": 10},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", get)

    assert asyncio.run(wait_for_write_quorum(10, "leader", 3, ["http://f1", "http://f2"], 0.1))


def test_repair_preserves_offset_and_replay(tmp_path):
    leader = SQLiteStore(str(tmp_path / "leader.sqlite3"))
    follower = SQLiteStore(str(tmp_path / "follower.sqlite3"))
    first = leader.mutate("t", "a", "CREATE", {"n": 1})
    second = leader.mutate("t", "a", "UPDATE", {"n": 2})
    third = leader.mutate("t", "a", "DELETE")

    follower.apply_events([first])
    assert follower.repair_state("t", "a", leader.read_state("t", "a"))
    assert follower.replication_offset() == 1
    assert not follower.repair_state("t", "a", state(1))
    assert follower.read_state("t", "a")["deleted"]

    follower.apply_events([second, third])
    assert follower.replication_offset() == 3
    assert follower.read_state("t", "a") == leader.read_state("t", "a")


def test_repair_rejects_equal_version_conflict(tmp_path):
    store = SQLiteStore(str(tmp_path / "follower.sqlite3"))
    assert store.repair_state("t", "a", state(2))
    payload = state(2)
    payload["value"] = {"other": True}

    with pytest.raises(ValueError):
        store.repair_state("t", "a", payload)


def test_repair_endpoint_only_accepts_follower(monkeypatch, tmp_path):
    monkeypatch.setenv("SHARD_DB_PATH", str(tmp_path / "api.sqlite3"))
    monkeypatch.setattr(shard, "REPLICA_ROLE", "leader")
    client = TestClient(shard.app)

    assert client.put(PATH + "/repair", json=state(2)).status_code == 403

    monkeypatch.setattr(shard, "REPLICA_ROLE", "follower")
    assert client.put(PATH + "/repair", json=state(2)).json() == {"repaired": True}
    assert client.put(PATH + "/repair", json=state(1)).json() == {"repaired": False}
    assert client.get(PATH + "/state").json() == state(2)
    assert client.get("/internal/replication/status").json()["last_offset"] == 0


def test_failed_write_quorum_is_not_success(monkeypatch, tmp_path):
    monkeypatch.setenv("SHARD_DB_PATH", str(tmp_path / "api.sqlite3"))
    monkeypatch.setenv("WRITE_QUORUM", "2")
    monkeypatch.setenv("FOLLOWER_URLS", "http://f1,http://f2")
    monkeypatch.setattr(shard, "REPLICA_ROLE", "leader")

    async def fail(*args):
        return False

    monkeypatch.setattr(shard, "wait_for_write_quorum", fail)
    client = TestClient(shard.app)
    response = client.post("/internal/tables/t/records", json={"key": "a", "value": {}})

    assert response.status_code == 503
    assert shard.get_store().read_state("t", "a")["version"] == 1


def test_public_quorum_read_and_exists(monkeypatch):
    mappings = (
        coordinator.tables,
        coordinator.records,
        coordinator.shards,
        coordinator.replica_sets,
        coordinator.read_positions,
    )

    for mapping in mappings:
        mapping.clear()

    coordinator.hash_ring.clear()
    monkeypatch.delenv("EXPECTED_SHARDS", raising=False)
    monkeypatch.setattr(coordinator, "QUORUM", QuorumConfig(2, 2))
    client = TestClient(coordinator.app)

    try:
        for member in MEMBERS:
            response = client.post(
                "/shards/register", json={"shard_id": "s", **member}
            )
            assert response.status_code == 201

        client.post("/tables", json={"name": "t", "partition_key": "id"})

        async def get(self, url):
            return httpx.Response(200, json=state(4, True), request=httpx.Request("GET", url))

        monkeypatch.setattr(httpx.AsyncClient, "get", get)
        response = client.get("/tables/t/records/a")
        assert response.status_code == 404
        assert response.headers["X-Record-Version"] == "4"
        response = client.get("/tables/t/records/a/exists")
        assert response.json() == {"exists": False}
        assert len(response.headers["X-Quorum-Replicas"].split(",")) == 2
        assert client.get("/quorum").json() == {"N": 3, "W": 2, "R": 2}
    finally:
        for mapping in mappings:
            mapping.clear()

        coordinator.hash_ring.clear()
