import pytest
from fastapi.testclient import TestClient

from coordinator import main as coordinator
from coordinator.topology import TopologyStore


@pytest.fixture
def config(monkeypatch, tmp_path):
    path = tmp_path / "coordinator.sqlite3"
    monkeypatch.setenv("COORDINATOR_DB_PATH", str(path))
    monkeypatch.setenv("EXPECTED_SHARDS", "shard-1,shard-2")
    monkeypatch.setenv("STAGED_SHARDS", "shard-3")
    coordinator.clear_runtime_topology()
    yield path
    coordinator.clear_runtime_topology()


def register(client, group):
    for suffix in ("leader", "follower-1", "follower-2"):
        host = group if suffix == "leader" else f"{group}-{suffix}"
        assert client.post("/shards/register", json={"shard_id": group,
            "replica_id": f"{group}-{suffix}", "role": "leader" if suffix == "leader" else "follower",
            "url": f"http://{host}:{8000 + int(group[-1])}"}).status_code == 201


def simulate_verified_commit(store, job_id):
    # Unit-test topology persistence independently of network/data migration.
    store.prepare_migration(job_id, {})
    store.begin_finalization(job_id)
    store.update_progress(job_id, {"phase": "verified"})
    store.commit_migration(job_id)


def test_catalogue_and_members_survive_restart(config):
    with TestClient(coordinator.app) as client:
        assert client.get("/ready").status_code == 503
        for group in ("shard-1", "shard-2", "shard-3"):
            register(client, group)
        assert client.post("/tables", json={"name": "t", "partition_key": "id"}).status_code == 201
        owners = [coordinator.hash_ring.get_shard("t", str(i)) for i in range(200)]
    with TestClient(coordinator.app) as client:
        assert client.get("/ready").status_code == 200
        assert coordinator.tables["t"] == {"name": "t", "partition_key": "id"}
        assert client.post("/tables", json={"name": "t", "partition_key": "other"}).status_code == 409
        state = client.get("/replica-sets").json()
        assert state["registered_replicas"] == 9
        assert state["active_shards"] == ["shard-1", "shard-2"]
        assert state["pending_shards"] == ["shard-3"]
        assert [coordinator.hash_ring.get_shard("t", str(i)) for i in range(200)] == owners
        assert client.post("/shards/register", json={"shard_id": "shard-3", "replica_id": "shard-3-leader", "role": "leader", "url": "http://shard-3:8003"}).status_code == 200


def test_interrupted_copy_preserves_source_generation(config):
    with TestClient(coordinator.app):
        store = coordinator.topology_store
        store.begin_migration("job-1", ["shard-1", "shard-2", "shard-3"])
        store.update_progress("job-1", {"copied": 10})
        with pytest.raises(ValueError, match="already running"):
            store.begin_migration("job-2", ["shard-1", "shard-3"])
    with TestClient(coordinator.app) as client:
        state = client.get("/shards/topology").json()
        assert state["generation"] == 1
        assert state["active_shards"] == ["shard-1", "shard-2"]
        assert state["migration"]["status"] == "aborted"
        assert state["migration"]["progress"] == {"copied": 10}
        with pytest.raises(ValueError):
            coordinator.topology_store.commit_migration("job-1")


def test_committed_generation_restored(config):
    with TestClient(coordinator.app) as client:
        for group in ("shard-1", "shard-2", "shard-3"):
            register(client, group)
        store = coordinator.topology_store
        store.begin_migration("job-1", ["shard-1", "shard-2", "shard-3"])
        # Simulate future worker's already verified commit; no data migration in this test.
        simulate_verified_commit(store, "job-1")
    with TestClient(coordinator.app) as client:
        state = client.get("/replica-sets").json()
        assert state["ring_generation"] == 2
        assert state["active_shards"] == ["shard-1", "shard-2", "shard-3"]
        assert state["hash_positions"] == 300
        assert state["pending_shards"] == []
        assert client.get("/ready").status_code == 200
        assert client.get("/shards/topology").json()["migration"]["status"] == "committed"


def test_persisted_membership_not_silently_replaced(config):
    store = TopologyStore(config, ["shard-1", "shard-2"], ["shard-1", "shard-2", "shard-3"])
    store.begin_migration("job", ["shard-1", "shard-2", "shard-3"])
    simulate_verified_commit(store, "job")
    with pytest.raises(ValueError, match="conflicts"):
        TopologyStore(config, ["shard-1", "shard-2"], ["shard-1", "shard-2"])


def test_scale_in_membership_persisted(config):
    with TestClient(coordinator.app) as client:
        for group in ("shard-1", "shard-2", "shard-3"):
            register(client, group)
        store = coordinator.topology_store
        store.begin_migration("add", ["shard-1", "shard-2", "shard-3"])
        simulate_verified_commit(store, "add")
        store.begin_migration("remove", ["shard-1", "shard-2"])
        simulate_verified_commit(store, "remove")
    with TestClient(coordinator.app) as client:
        state = client.get("/replica-sets").json()
        assert state["ring_generation"] == 3
        assert state["hash_positions"] == 200
        assert state["pending_shards"] == ["shard-3"]
        assert client.get("/ready").status_code == 200
