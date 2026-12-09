import asyncio

import httpx
import pytest
from fastapi import HTTPException

from coordinator.quorum import read_quorum
from shard.storage import SQLiteStore


def state(timestamp, origin='shard-1', version=1, value=None, deleted=False):
    return dict(key='a', value=None if deleted else (value if value is not None else {'n': timestamp}),
                version=version, deleted=deleted, timestamp_ns=timestamp,
                origin=origin, timestamp_legacy=False)


def event(sequence, payload):
    return dict(payload, sequence=sequence, table='t', operation='DELETE' if payload['deleted'] else 'UPDATE')


@pytest.mark.parametrize('reverse', [False, True])
def test_timestamp_and_origin_order_independent_of_arrival(tmp_path, reverse):
    store = SQLiteStore(str(tmp_path / 'f.db'))
    old = state(1000, 'shard-1', 20)
    newest = state(1000, 'shard-2', 1)
    ordered = [old, newest] if not reverse else [newest, old]
    for i, payload in enumerate(ordered, 1):
        assert store.apply_events([event(i, payload)]) == i
    assert store.read_state('t', 'a') == newest
    assert store.replication_offset() == 2


def test_newer_timestamp_beats_higher_counter_and_stale_repair(tmp_path):
    store = SQLiteStore(str(tmp_path / 'f.db'))
    newer = state(2000, version=2)
    older = state(1000, version=50)
    assert store.repair_state('t', 'a', older)
    assert store.repair_state('t', 'a', newer)
    assert not store.repair_state('t', 'a', older)
    assert not store.repair_state('t', 'a', newer)
    assert store.read_state('t', 'a') == newer
    assert store.replication_offset() == 0


def test_tombstone_rejects_stale_replay_and_allows_newer_create(tmp_path):
    store = SQLiteStore(str(tmp_path / 'f.db'))
    old = state(1000, version=9)
    tombstone = state(2000, version=2, deleted=True)
    assert store.apply_events([event(1, old), event(2, tombstone), event(3, old)]) == 3
    assert not store.repair_state('t', 'a', old)
    assert store.read_state('t', 'a') == tombstone
    assert store.live_record_count() == 0
    reopened = SQLiteStore(store.path)
    assert reopened.apply_events([event(1, old)]) == 3
    assert reopened.read_state('t', 'a') == tombstone
    recreated = reopened.mutate('t', 'a', 'CREATE', {'new': True})
    assert recreated['timestamp_ns'] > tombstone['timestamp_ns']
    assert reopened.live_record_count() == 1


def test_corrupt_identity_rolls_back_batch_and_offset(tmp_path):
    store = SQLiteStore(str(tmp_path / 'f.db'))
    payload = state(1000)
    with pytest.raises(ValueError, match='identity'):
        store.apply_events([event(1, payload), event(2, dict(payload, value={'different': True}))])
    assert store.replication_offset() == 0
    assert store.read_state('t', 'a')['version'] == 0


def test_replay_receipt_survives_restart_and_detects_changed_old_payload(tmp_path):
    store = SQLiteStore(str(tmp_path / 'f.db'))
    first = event(1, state(1000))
    second = event(2, state(2000, version=2))
    assert store.apply_events([first, second]) == 2
    reopened = SQLiteStore(store.path)
    assert reopened.apply_events([first, second]) == 2
    with pytest.raises(ValueError, match='Conflicting replay'):
        reopened.apply_events([dict(first, value={'different': True})])
    assert reopened.replication_offset() == 2
    assert reopened.read_state('t', 'a') == state(2000, version=2)


def test_legacy_offset_without_receipt_never_reapplies(tmp_path):
    import sqlite3
    store = SQLiteStore(str(tmp_path / 'f.db'))
    first = event(1, state(1000))
    store.apply_events([first])
    with sqlite3.connect(store.path) as db:
        db.execute('DELETE FROM applied_event_receipts')
    assert store.apply_events([first]) == 1
    with pytest.raises(ValueError, match='identity'):
        store.apply_events([dict(first, value={'different': True})])
    assert store.apply_events([event(1, state(2000))]) == 1
    assert store.read_state('t', 'a') == state(1000)


MEMBERS = [dict(replica_id=role, role='leader' if role == 'leader' else 'follower',
                url=f'http://{role}') for role in ('f1', 'f2', 'leader')]
PATH = '/internal/tables/t/records/a'


def mock_quorum(monkeypatch, states):
    repairs = []
    async def get(self, url):
        return httpx.Response(200, json=states[httpx.URL(url).host], request=httpx.Request('GET', url))
    async def put(self, url, json):
        repairs.append((httpx.URL(url).host, json))
        return httpx.Response(200, json={'repaired': True}, request=httpx.Request('PUT', url))
    monkeypatch.setattr(httpx.AsyncClient, 'get', get)
    monkeypatch.setattr(httpx.AsyncClient, 'put', put)
    return repairs


def test_quorum_selects_timestamp_and_repairs_equal_counter_conflicts(monkeypatch):
    winner = state(2000, 'shard-2', 1, deleted=True)
    repairs = mock_quorum(monkeypatch, {'f1': state(1000, version=99),
                                        'f2': state(2000, 'shard-1'), 'leader': winner})
    newest, headers = asyncio.run(read_quorum(MEMBERS, PATH, 'a', 3))
    assert newest.model_dump() == winner
    assert headers['X-Repaired-Replicas'] == 'f1,f2'
    assert repairs == [('f1', winner), ('f2', winner)]


def test_quorum_rejects_corrupt_stale_pair_even_with_newer_winner(monkeypatch):
    stale = state(1000)
    repairs = mock_quorum(monkeypatch, {'f1': stale, 'f2': dict(stale, value={'other': True}),
                                        'leader': state(2000)})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(read_quorum(MEMBERS, PATH, 'a', 3))
    assert exc.value.status_code == 502
    assert not repairs


def test_read_repair_does_not_write_to_leader(monkeypatch):
    winner = state(2000)
    repairs = mock_quorum(monkeypatch, {'f1': winner, 'f2': state(1000), 'leader': state(1000)})
    newest, _ = asyncio.run(read_quorum(MEMBERS, PATH, 'a', 3))
    assert newest.model_dump() == winner
    assert repairs == [('f2', winner)]
