
import httpx
import pytest
from fastapi.testclient import TestClient

from coordinator import main as service


@pytest.fixture
def topology(monkeypatch):
    monkeypatch.delenv("EXPECTED_SHARDS", raising=False)

    for mapping in (
        service.tables,
        service.records,
        service.shards,
        service.replica_sets,
        service.read_positions,
    ):
        mapping.clear()

    service.hash_ring.clear()
    client = TestClient(service.app)

    for suffix, role in (
        ("leader", "leader"),
        ("follower-1", "follower"),
        ("follower-2", "follower"),
    ):
        replica_id = f"shard-1-{suffix}"
        response = client.post(
            "/shards/register",
            json={
                "shard_id": "shard-1",
                "replica_id": replica_id,
                "role": role,
                "url": f"http://{replica_id}",
            },
        )
        assert response.status_code == 201

    assert client.post(
        "/tables", json={"name": "t", "partition_key": "id"}
    ).status_code == 201

    yield client

    for mapping in (
        service.tables,
        service.records,
        service.shards,
        service.replica_sets,
        service.read_positions,
    ):
        mapping.clear()

    service.hash_ring.clear()


def test_round_robin_uses_all_three_replicas(topology, monkeypatch):
    async def fake_get(self, url):
        return httpx.Response(200, json={"key": "a", "value": {}})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    ids = []

    for _ in range(6):
        response = topology.get("/tables/t/records/a?consistency=eventual")
        assert response.status_code == 200
        ids.append(response.headers["X-Replica-Id"])

    assert ids[:3] == ids[3:]
    assert len(set(ids)) == 3


def test_unavailable_replica_is_skipped(topology, monkeypatch):
    async def fake_get(self, url):
        if "follower-1" in url:
            raise httpx.ConnectError("offline")

        return httpx.Response(200, json={"exists": True})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    response = topology.get("/tables/t/records/a/exists?consistency=eventual")

    assert response.status_code == 200
    assert response.json() == {"exists": True}
    assert response.headers["X-Replica-Id"] == "shard-1-follower-2"

    ids = [response.headers["X-Replica-Id"]]

    for _ in range(5):
        response = topology.get("/tables/t/records/a/exists?consistency=eventual")
        assert response.status_code == 200
        ids.append(response.headers["X-Replica-Id"])

    assert ids.count("shard-1-follower-2") == 3
    assert ids.count("shard-1-leader") == 3


def test_no_available_replicas_returns_503(topology, monkeypatch):
    async def fake_get(self, url):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    response = topology.get("/tables/t/records/a?consistency=eventual")

    assert response.status_code == 503


def test_eventual_missing_record_is_not_retried(topology, monkeypatch):
    calls = []

    async def fake_get(self, url):
        calls.append(url)

        return httpx.Response(404, json={"detail": "Record not found"})

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)

    response = topology.get("/tables/t/records/a?consistency=eventual")

    assert response.status_code == 404
    assert len(calls) == 1
    assert response.headers["X-Replica-Id"] == "shard-1-follower-1"
