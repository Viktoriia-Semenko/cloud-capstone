import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from shard import main as service
from shard.storage import SQLiteStore, RecordExists, RecordMissing


@pytest.fixture
def store(tmp_path):
    return SQLiteStore(str(tmp_path / "replica.sqlite3"))


def test_order_and_per_key_versions(store):
    first = store.mutate("t", "a", "CREATE", {"name": "Anna"})
    second = store.mutate("t", "b", "CREATE", {})
    third = store.mutate("t", "a", "UPDATE", {"name": "Maria"})
    fourth = store.mutate("t", "a", "DELETE")
    fifth = store.mutate("t", "a", "CREATE", {"name": "Kate"})

    assert [e["sequence"] for e in (first, second, third, fourth, fifth)] == [1, 2, 3, 4, 5]
    assert [e["version"] for e in (first, second, third, fourth, fifth)] == [1, 1, 2, 3, 4]
    assert fourth["deleted"] and fourth["value"] is None
    assert store.read_state("t", "a")["value"] == {"name": "Kate"}


def test_pagination_and_independent_consumers(store):
    for key in ("1", "2", "3"):
        store.mutate("t", key, "CREATE", {})

    page = store.read_events(0, 2)
    assert page == store.read_events(0, 2)
    assert page["next_offset"] == 2

    tail = store.read_events(page["next_offset"], 2)
    assert [e["sequence"] for e in tail["events"]] == [3]
    assert store.read_events(3) == {"events": [], "next_offset": 3}


def test_reopen_preserves_records_tombstones_and_log(store):
    store.mutate("t", "live", "CREATE", {"n": 1})
    store.mutate("t", "gone", "CREATE", {})
    store.mutate("t", "gone", "DELETE")

    reopened = SQLiteStore(store.path)

    assert reopened.read_state("t", "live")["value"] == {"n": 1}
    gone = reopened.read_state("t", "gone")
    assert gone == {
        "key": "gone",
        "value": None,
        "version": 2,
        "deleted": True,
        "timestamp_ns": store.read_events()["events"][-1]["timestamp_ns"],
        "origin": "shard-1",
        "timestamp_legacy": False,
    }
    assert reopened.read_events() == store.read_events()
    assert reopened.mutate("t", "live", "UPDATE", {"n": 2})["sequence"] == 4


def test_rejected_mutations_do_not_append_events(store):
    store.mutate("t", "a", "CREATE", {})

    with pytest.raises(RecordExists):
        store.mutate("t", "a", "CREATE", {})

    with pytest.raises(RecordMissing):
        store.mutate("t", "missing", "UPDATE", {})

    with pytest.raises(RecordMissing):
        store.mutate("t", "missing", "DELETE")

    assert len(store.read_events()["events"]) == 1
    assert store.read_state("t", "a")["version"] == 1


def test_atomic_rollback_when_log_insert_fails(store):
    store.mutate("t", "a", "CREATE", {"n": 1})

    with sqlite3.connect(store.path) as db:
        db.execute(
            "CREATE TRIGGER reject_event BEFORE INSERT ON events "
            "BEGIN SELECT RAISE(ABORT, 'test failure'); END"
        )

    with pytest.raises(sqlite3.IntegrityError):
        store.mutate("t", "a", "UPDATE", {"n": 2})
    assert store.read_state("t", "a")["value"] == {"n": 1}
    assert store.read_state("t", "a")["version"] == 1

    assert len(store.read_events()["events"]) == 1


def test_concurrent_updates_are_serialised(store):
    store.mutate("t", "a", "CREATE", {})

    with ThreadPoolExecutor(max_workers=5) as pool:
        events = list(
            pool.map(
                lambda n: store.mutate("t", "a", "UPDATE", {"n": n}),
                range(20),
            )
        )

    assert sorted(e["version"] for e in events) == list(range(2, 22))

    log = store.read_events()["events"]
    assert [e["sequence"] for e in log] == list(range(1, 22))
    assert [e["version"] for e in log] == list(range(1, 22))
    assert store.read_state("t", "a")["value"] == log[-1]["value"]


def test_replica_storage_is_independent(store, tmp_path):
    follower = SQLiteStore(str(tmp_path / "follower.sqlite3"))
    store.mutate("t", "a", "CREATE", {})

    assert follower.read_state("t", "a")["version"] == 0
    assert follower.read_events()["events"] == []


def test_http_crud_state_and_log(monkeypatch, tmp_path):
    monkeypatch.setenv("SHARD_DB_PATH", str(tmp_path / "api.sqlite3"))
    monkeypatch.setattr(service, "REPLICA_ROLE", "leader")

    client = TestClient(service.app)
    path = "/internal/tables/demo/records"

    assert client.post(path, json={"key": "1", "value": {"n": 1}}).status_code == 201
    assert client.get(path + "/1").json() == {"key": "1", "value": {"n": 1}}
    assert client.put(path + "/1", json={"value": {"n": 2}}).status_code == 200

    assert client.delete(path + "/1").status_code == 204
    assert client.get(path + "/1").status_code == 404
    assert client.get(path + "/1/exists").json() == {"exists": False}
    state = client.get(path + "/1/state").json()
    assert state == {
        "key": "1",
        "value": None,
        "version": 3,
        "deleted": True,
        "timestamp_ns": service.get_store().read_events()["events"][-1]["timestamp_ns"],
        "origin": service.SHARD_ID,
        "timestamp_legacy": False,
    }

    log = client.get(
        "/internal/replication/log",
        params={"after": 1, "limit": 1},
    ).json()
    assert log["events"][0]["operation"] == "UPDATE" and log["next_offset"] == 2
    assert client.get("/internal/replication/log?after=-1").status_code == 422
    assert client.get("/internal/replication/log?limit=1001").status_code == 422

    monkeypatch.setattr(service, "REPLICA_ROLE", "follower")
    assert client.get("/internal/replication/log").status_code == 403
