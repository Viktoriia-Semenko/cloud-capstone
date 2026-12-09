import httpx
import pytest
from fastapi.testclient import TestClient

from coordinator import main as coordinator


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("EXPECTED_SHARDS", "shard-1,shard-2")
    monkeypatch.setenv("STAGED_SHARDS", "shard-3")
    for mapping in (coordinator.shards, coordinator.replica_sets):
        mapping.clear()
    coordinator.hash_ring.clear()
    client = TestClient(coordinator.app)
    for shard in ("shard-1", "shard-2"):
        for suffix in ("leader", "follower-1", "follower-2"):
            assert register(client, shard, suffix).status_code == 201
    yield client
    for mapping in (coordinator.shards, coordinator.replica_sets):
        mapping.clear()
    coordinator.hash_ring.clear()


def register(client, shard="shard-3", suffix="leader", url=None):
    role = "leader" if suffix == "leader" else "follower"
    host = shard if role == "leader" else f"{shard}-{suffix}"
    port = 8003 if shard == "shard-3" else 8001
    return client.post("/shards/register", json={"shard_id": shard,
        "replica_id": f"{shard}-{suffix}", "role": role,
        "url": url or f"http://{host}:{port}"})


def mock_readiness(monkeypatch, unhealthy=None, wrong_identity=False):
    def response(request):
        host = request.url.host
        leader = host == "shard-3"
        if host == unhealthy:
            return httpx.Response(503)
        if request.url.path == "/ready":
            return httpx.Response(200, json={"status": "ready"})
        return httpx.Response(200, json={"status": "ok", "shard_id": "shard-3",
            "replica_id": "wrong" if wrong_identity else ("shard-3-leader" if leader else host),
            "role": "leader" if leader else "follower"})
    monkeypatch.setattr(coordinator, "traced_client", lambda **kwargs:
        httpx.AsyncClient(transport=httpx.MockTransport(response), **kwargs))


def test_partial_registration_preserves_active_ring(client):
    before = [coordinator.hash_ring.get_shard("t", str(i)) for i in range(500)]
    assert register(client).status_code == 201
    assert register(client).status_code == 200
    topology = client.get("/replica-sets").json()
    assert topology["pending_shards"] == ["shard-3"]
    assert topology["registered_replicas"] == 7
    assert topology["hash_positions"] == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/shards/candidate/shard-3").json()["status"] == "pending"
    assert [coordinator.hash_ring.get_shard("t", str(i)) for i in range(500)] == before


def test_complete_healthy_group_previews_300_positions(client, monkeypatch):
    mock_readiness(monkeypatch)
    before = [coordinator.hash_ring.get_shard("t", str(i)) for i in range(500)]
    for suffix in ("follower-1", "follower-2", "leader"):
        assert register(client, suffix=suffix).status_code == 201
    result = client.get("/shards/candidate/shard-3").json()
    assert result == {"shard_id": "shard-3", "status": "eligible", "registered_replicas": 3,
        "active_shards": ["shard-1", "shard-2"], "active_hash_positions": 200,
        "candidate_shards": ["shard-1", "shard-2", "shard-3"], "candidate_hash_positions": 300}
    assert client.get("/replica-sets").json()["registered_replicas"] == 9
    assert [coordinator.hash_ring.get_shard("t", str(i)) for i in range(500)] == before


@pytest.mark.parametrize("wrong_identity", [False, True])
def test_full_group_not_eligible_when_readiness_or_identity_fails(client, monkeypatch, wrong_identity):
    mock_readiness(monkeypatch, unhealthy=None if wrong_identity else "shard-3-follower-1", wrong_identity=wrong_identity)
    for suffix in ("leader", "follower-1", "follower-2"):
        assert register(client, suffix=suffix).status_code == 201
    result = client.get("/shards/candidate/shard-3").json()
    assert result["status"] == "pending"
    assert result["candidate_hash_positions"] == 200
    assert client.get("/ready").status_code == 200


def test_unknown_groups_and_untrusted_urls_are_rejected(client):
    assert register(client, shard="shard-4").status_code == 409
    assert register(client, url="http://127.0.0.1:8000").status_code == 409
    assert register(client, suffix="follower-3").status_code == 409
    assert client.get("/shards/candidate/shard-4").status_code == 404
    assert client.get("/replica-sets").json()["registered_replicas"] == 6


def test_staging_is_opt_in(client, monkeypatch):
    monkeypatch.delenv("STAGED_SHARDS")
    assert register(client).status_code == 409
