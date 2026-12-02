import pytest
from fastapi.testclient import TestClient
from coordinator.main import app, tables, records, shards, replica_sets, hash_ring
from shard import main as storage

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_topology(monkeypatch):
    monkeypatch.setenv("EXPECTED_SHARDS", "shard-1,shard-2")
    for mapping in (tables, records, shards, replica_sets):
        mapping.clear()
    hash_ring.clear()
    yield
    for mapping in (tables, records, shards, replica_sets):
        mapping.clear()
    hash_ring.clear()


def register(shard_id, suffix, role):
    replica_id = f"{shard_id}-{suffix}"
    return client.post("/shards/register", json={
        "shard_id": shard_id, "replica_id": replica_id,
        "role": role, "url": f"http://{replica_id}:8001",
    })


def test_two_replica_sets_keep_two_logical_hash_ring_members():
    for shard_id in ("shard-1", "shard-2"):
        assert register(shard_id, "follower-1", "follower").status_code == 201
        assert register(shard_id, "leader", "leader").status_code == 201
        assert register(shard_id, "follower-2", "follower").status_code == 201
    result = client.get("/replica-sets").json()
    assert result["logical_shards"] == 2
    assert result["registered_replicas"] == 6
    assert result["hash_positions"] == 200
    assert set(shards) == {"shard-1", "shard-2"}
    assert client.get("/ready").status_code == 200
    assert {member["role"] for member in result["replica_sets"]["shard-1"]} == {"leader", "follower"}


def test_partial_topology_blocks_distributed_crud():
    assert register("shard-1", "follower-1", "follower").status_code == 201
    assert hash_ring.position_count == 0
    assert client.get("/ready").status_code == 503
    assert client.post("/tables", json={"name": "test", "partition_key": "id"}).status_code == 201
    assert client.post("/tables/test/records", json={"key": "1", "value": {}}).status_code == 503
    assert records["test"] == {}


def test_duplicate_registration_and_conflicting_role():
    assert register("shard-1", "leader", "leader").status_code == 201
    assert register("shard-1", "leader", "leader").status_code == 200
    assert register("shard-1", "leader", "follower").status_code == 409
    assert register("shard-1", "another-leader", "leader").status_code == 409
    assert hash_ring.position_count == 100


def test_fixed_replica_set_size_and_known_shards():
    assert register("shard-1", "follower-1", "follower").status_code == 201
    assert register("shard-1", "follower-2", "follower").status_code == 201
    assert register("shard-1", "follower-3", "follower").status_code == 409
    assert register("shard-1", "leader", "leader").status_code == 201
    assert register("shard-3", "leader", "leader").status_code == 409


def test_followers_reject_direct_mutations(monkeypatch):
    monkeypatch.setattr(storage, "REPLICA_ROLE", "follower")
    follower = TestClient(storage.app)
    path = "/internal/tables/test/records"
    assert follower.post(path, json={"key": "1", "value": {}}).status_code == 403
    assert follower.put(path + "/1", json={"value": {}}).status_code == 403
    assert follower.delete(path + "/1").status_code == 403
