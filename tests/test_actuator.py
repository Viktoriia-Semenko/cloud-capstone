import sqlite3

import pytest
from fastapi.testclient import TestClient

from coordinator import main as coordinator
from observability import build_info
from shard import main as shard
from shard.storage import SQLiteStore


@pytest.fixture
def clean_topology(monkeypatch):
    monkeypatch.setenv("EXPECTED_SHARDS", "shard-1")
    for mapping in (coordinator.shards, coordinator.replica_sets):
        mapping.clear()
    coordinator.hash_ring.clear()
    yield
    for mapping in (coordinator.shards, coordinator.replica_sets):
        mapping.clear()
    coordinator.hash_ring.clear()


def test_coordinator_liveness_and_readiness(clean_topology):
    client = TestClient(coordinator.app)
    assert client.get("/health").json() == {"status": "ok", "service": "coordinator"}
    assert client.get("/ready").status_code == 503
    for index, role in enumerate(("leader", "follower", "follower")):
        assert client.post("/shards/register", json={
            "shard_id": "shard-1", "replica_id": f"replica-{index}",
            "role": role, "url": f"http://replica-{index}:8001",
        }).status_code == 201
        topology = client.get("/replica-sets").json()
        assert topology["active_shards"] == (["shard-1"] if index == 2 else [])
        assert client.get("/ready").status_code == (200 if index == 2 else 503)


@pytest.mark.parametrize("role", ["leader", "follower"])
def test_shard_health_and_readiness(tmp_path, monkeypatch, role):
    store = SQLiteStore(str(tmp_path / "replica.db"))
    monkeypatch.setattr(shard, "get_store", lambda: store)
    monkeypatch.setattr(shard, "REPLICA_ROLE", role)
    client = TestClient(shard.app)
    assert client.get("/health").json()["role"] == role
    assert client.get("/ready").json() == {"status": "ready"}
    with sqlite3.connect(store.path) as db:
        db.execute("DROP TABLE records")
    assert client.get("/ready").status_code == 503
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("raw,expected", [(None, "unknown"), ("main", "unknown"),
                                           ("a" * 40, "a" * 40), ("invalid\ntext", "unknown")])
def test_version_identity_on_both_services(tmp_path, monkeypatch, raw, expected):
    path = tmp_path / ".build-revision"
    if raw is not None:
        path.write_text(raw)
    monkeypatch.setattr(build_info, "BUILD_FILE", path)
    # Runtime environment cannot override an already embedded identity.
    monkeypatch.setenv("BUILD_REVISION", "b" * 40)
    for module, service in ((coordinator, "coordinator"), (shard, "shard")):
        response = TestClient(module.app).get("/version")
        assert response.status_code == 200
        result = response.json()
        assert result["service"] == service
        assert result["build_version"] == expected
        assert result["build_status"] == ("unknown" if expected == "unknown" else "known")
        if service == "shard":
            assert result["replica_id"] == shard.REPLICA_ID


def test_version_is_monitoring_traffic(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from observability.metrics import HttpMetrics
    metrics = HttpMetrics("coordinator")
    metrics.observe({"route": SimpleNamespace(path="/version"), "method": "GET"}, 200, 0.01)
    labels = dict(service="coordinator", shard_id="", replica_id="", route="/version",
                  method="GET", traffic="monitoring", status_class="2xx")
    assert metrics.registry.get_sample_value("capstone_http_requests_total", labels) == 1
    assert metrics.registry.get_sample_value("capstone_sli_request_duration_seconds_count",
                                             {"service": "coordinator", "outcome": "non_server_error"}) == 0
