import asyncio
import sqlite3

import httpx
import pytest

from shard.replication import FollowerReplication
from shard.storage import SQLiteStore


@pytest.fixture
def stores(tmp_path):
    leader = SQLiteStore(str(tmp_path / "leader.sqlite3"))
    follower = SQLiteStore(str(tmp_path / "follower.sqlite3"))

    return leader, follower


def test_replay_preserves_versions_and_tombstones(stores):
    leader, follower = stores

    leader.mutate("t", "a", "CREATE", {"n": 1})
    leader.mutate("t", "a", "UPDATE", {"n": 2})
    leader.mutate("t", "a", "DELETE")
    leader.mutate("t", "b", "CREATE", {})

    events = leader.read_events()["events"]

    assert follower.apply_events(events) == 4
    assert follower.read_state("t", "a") == leader.read_state("t", "a")
    assert follower.read_state("t", "b") == leader.read_state("t", "b")
    assert follower.read_events()["events"] == []
    assert follower.apply_events(events) == 4


def test_restart_resumes_from_persisted_offset(stores):
    leader, follower = stores

    leader.mutate("t", "a", "CREATE", {})
    follower.apply_events(leader.read_events()["events"])
    leader.mutate("t", "a", "UPDATE", {"n": 2})

    reopened = SQLiteStore(follower.path)
    worker = FollowerReplication(reopened, "http://leader")
    offsets = []

    def handler(request):
        offset = int(request.url.params["after"])
        offsets.append(offset)
        page = leader.read_events(offset)

        return httpx.Response(200, json=page)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            assert await worker.sync_once(client) == 1
            assert await worker.sync_once(client) == 0

    asyncio.run(run())

    assert worker.startup_offset == 1
    assert offsets == [1, 2]
    assert reopened.replication_offset() == 2
    assert reopened.read_state("t", "a") == leader.read_state("t", "a")


def test_missing_sequence_rolls_back_entire_batch(stores):
    leader, follower = stores

    first = leader.mutate("t", "a", "CREATE", {})
    leader.mutate("t", "a", "UPDATE", {"n": 2})
    third = leader.mutate("t", "a", "DELETE")

    with pytest.raises(ValueError, match="gap"):
        follower.apply_events([first, third])

    assert follower.replication_offset() == 0
    assert follower.read_state("t", "a")["version"] == 0


def test_offset_failure_rolls_back_record_state(stores):
    leader, follower = stores
    event = leader.mutate("t", "a", "CREATE", {})

    with sqlite3.connect(follower.path) as db:
        db.execute(
            "CREATE TRIGGER reject_offset BEFORE UPDATE ON replication_progress "
            "BEGIN SELECT RAISE(ABORT, 'test failure'); END"
        )

    with pytest.raises(sqlite3.IntegrityError):
        follower.apply_events([event])

    assert follower.replication_offset() == 0
    assert follower.read_state("t", "a")["version"] == 0


def test_stale_duplicate_does_not_restore_deleted_record(stores):
    leader, follower = stores
    first = leader.mutate("t", "a", "CREATE", {})
    second = leader.mutate("t", "a", "DELETE")

    follower.apply_events([first, second])
    follower.apply_events([first])

    assert follower.replication_offset() == 2
    assert follower.read_state("t", "a")["deleted"] is True


def test_invalid_log_page_does_not_advance_offset(stores):
    leader, follower = stores
    event = leader.mutate("t", "a", "CREATE", {})
    worker = FollowerReplication(follower, "http://leader")

    def handler(request):
        return httpx.Response(
            200,
            json={"events": [event], "next_offset": 2},
        )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            with pytest.raises(ValueError, match="Invalid replication log page"):
                await worker.sync_once(client)

    asyncio.run(run())

    assert follower.replication_offset() == 0
