import sqlite3

import pytest
from fastapi.testclient import TestClient

from shard import main as service
from shard.storage import SQLiteStore


def test_scan_stable_pages_include_tombstones(tmp_path):
    store = SQLiteStore(str(tmp_path / 'source.db'))
    for table, key in [('b', 'a'), ('a', 'b'), ('a', 'a')]:
        store.mutate(table, key, 'CREATE', {'key': key})
    store.mutate('a', 'b', 'DELETE')
    first = store.scan_states(limit=2)
    assert [(r['table'], r['key'], r['deleted']) for r in first['records']] == [
        ('a', 'a', False), ('a', 'b', True)]
    assert first['next_cursor'] == ['a', 'b']
    tail = store.scan_states(tuple(first['next_cursor']), 2)
    assert [(r['table'], r['key']) for r in tail['records']] == [('b', 'a')]
    assert tail['next_cursor'] is None


def test_import_preserves_identity_replicates_and_retries(tmp_path):
    source = SQLiteStore(str(tmp_path / 'source.db'), 'shard-1')
    dest = SQLiteStore(str(tmp_path / 'dest.db'), 'shard-3')
    follower = SQLiteStore(str(tmp_path / 'follower.db'), 'shard-3')
    source.mutate('t', 'a', 'CREATE', {'n': 1})
    original = source.read_state('t', 'a')
    assert dest.import_state('t', original) == {'applied': True, 'sequence': 1}
    assert dest.import_state('t', original) == {'applied': False, 'sequence': 1}
    source.mutate('t', 'a', 'DELETE')
    tombstone = source.read_state('t', 'a')
    assert dest.import_state('t', tombstone) == {'applied': True, 'sequence': 2}
    assert dest.import_state('t', original) == {'applied': False, 'sequence': 2}
    assert follower.apply_events(dest.read_events()['events']) == 2
    assert follower.read_state('t', 'a') == dest.read_state('t', 'a') == tombstone
    assert source.read_state('t', 'a') == tombstone
    assert SQLiteStore(dest.path, 'shard-3').read_state('t', 'a') == tombstone


def test_equal_counter_different_origins_are_not_log_collisions(tmp_path):
    dest = SQLiteStore(str(tmp_path / 'dest.db'), 'shard-3')
    dest.mutate('t', 'a', 'CREATE', {'n': 1})
    original = dest.read_state('t', 'a')
    incoming = dict(original, timestamp_ns=original['timestamp_ns'] + 1,
                    origin='shard-1', value={'n': 2})
    assert dest.import_state('t', incoming)['sequence'] == 2
    assert [e['version'] for e in dest.read_events()['events']] == [1, 1]
    assert dest.read_state('t', 'a') == incoming
    assert dest.mutate('t', 'a', 'UPDATE', {})['version'] == 2


def test_conflict_and_log_failure_are_atomic(tmp_path):
    store = SQLiteStore(str(tmp_path / 'dest.db'))
    store.mutate('t', 'a', 'CREATE', {'n': 1})
    first = store.read_state('t', 'a')
    with pytest.raises(ValueError, match='identity'):
        store.import_state('t', dict(first, value={'n': 2}))
    with sqlite3.connect(store.path) as db:
        db.execute("CREATE TRIGGER reject_import BEFORE INSERT ON events "
                   "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        store.import_state('t', dict(first, timestamp_ns=first['timestamp_ns'] + 1, value={'n': 3}))
    assert store.read_state('t', 'a') == first
    assert store.latest_sequence() == 1


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv('SHARD_DB_PATH', str(tmp_path / 'api.db'))
    monkeypatch.setenv('MIGRATION_TOKEN', 'test-token')
    monkeypatch.setenv('WRITE_QUORUM', '1')
    monkeypatch.setenv('FOLLOWER_URLS', 'http://f1:8001,http://f2:8001')
    monkeypatch.setattr(service, 'REPLICA_ROLE', 'leader')
    return TestClient(service.app)


def test_migration_access_is_fail_closed(api, monkeypatch):
    url = '/internal/migration/scan'
    assert api.get(url).status_code == 403
    assert api.get(url, headers={'X-Migration-Token': 'wrong'}).status_code == 403
    headers = {'X-Migration-Token': 'test-token'}
    assert api.get(url, headers=headers).json() == {'records': [], 'next_cursor': None}
    assert api.get(url, params={'after_key': 'a'}, headers=headers).status_code == 422
    monkeypatch.setattr(service, 'REPLICA_ROLE', 'follower')
    assert api.get(url, headers=headers).status_code == 403
    monkeypatch.setattr(service, 'REPLICA_ROLE', 'leader')
    monkeypatch.delenv('MIGRATION_TOKEN')
    assert api.get(url, headers=headers).status_code == 403


def test_import_requires_all_replicas_even_on_retry(api, monkeypatch, tmp_path):
    source = SQLiteStore(str(tmp_path / 'source.db'))
    source.mutate('t', 'a', 'CREATE', {})
    payload = {'table': 't', 'state': source.read_state('t', 'a')}
    headers = {'X-Migration-Token': 'test-token'}
    url = '/internal/migration/import'
    calls = []

    async def ack(sequence, replica, writes, urls, timeout):
        calls.append((sequence, writes, urls))
        return len(calls) > 1

    monkeypatch.setattr(service, 'wait_for_write_quorum', ack)
    assert api.post(url, json=payload).status_code == 403
    assert api.post(url, json=payload, headers=headers).status_code == 503
    response = api.post(url, json=payload, headers=headers)
    assert response.status_code == 200
    assert response.json() == {'applied': False, 'sequence': 1}
    assert [(c[0], c[1]) for c in calls] == [(1, 3), (1, 3)]
    assert service.get_store().latest_sequence() == 1
