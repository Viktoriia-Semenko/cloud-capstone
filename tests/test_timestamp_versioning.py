import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from coordinator.quorum import ReplicaState
from shard.storage import SQLiteStore


def test_same_time_backward_clock_and_restart(tmp_path, monkeypatch):
    path = str(tmp_path / 'leader.db')
    store = SQLiteStore(path, 'shard-2')
    monkeypatch.setattr('shard.storage.time.time_ns', lambda: 1000)
    first = store.mutate('t', 'a', 'CREATE', {})
    second = store.mutate('t', 'a', 'UPDATE', {'n': 2})
    monkeypatch.setattr('shard.storage.time.time_ns', lambda: 900)
    reopened = SQLiteStore(path, 'shard-2')
    third = reopened.mutate('t', 'a', 'DELETE')
    fourth = reopened.mutate('t', 'a', 'CREATE', {})
    assert [e['timestamp_ns'] for e in (first, second, third, fourth)] == [1000, 1001, 1002, 1003]
    assert [e['version'] for e in reopened.read_events()['events']] == [1, 2, 3, 4]
    assert all(e['origin'] == 'shard-2' and not e['timestamp_legacy'] for e in reopened.read_events()['events'])
    assert reopened.read_state('t', 'a')['timestamp_ns'] == 1003


def test_concurrent_timestamps_are_atomic(tmp_path, monkeypatch):
    store = SQLiteStore(str(tmp_path / 'leader.db'))
    monkeypatch.setattr('shard.storage.time.time_ns', lambda: 1000)
    store.mutate('t', 'a', 'CREATE', {})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: store.mutate('t', 'a', 'UPDATE', {'n': n}), range(12)))
    assert [e['timestamp_ns'] for e in store.read_events()['events']] == list(range(1000, 1013))


def test_upgrade_m3_leader_and_follower_preserves_offsets(tmp_path):
    schema = '''
        CREATE TABLE records (table_name TEXT NOT NULL, record_key TEXT NOT NULL,
            value_json TEXT, version INTEGER NOT NULL CHECK(version > 0),
            deleted INTEGER NOT NULL CHECK(deleted IN (0,1)), PRIMARY KEY(table_name, record_key));
        CREATE TABLE events (sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            table_name TEXT NOT NULL, record_key TEXT NOT NULL,
            operation TEXT NOT NULL CHECK(operation IN ('CREATE','UPDATE','DELETE')),
            value_json TEXT, version INTEGER NOT NULL CHECK(version > 0),
            UNIQUE(table_name, record_key, version));
        CREATE TABLE replication_progress (id INTEGER PRIMARY KEY CHECK(id=1),
            last_offset INTEGER NOT NULL CHECK(last_offset>=0));
    '''
    leader_path, follower_path = (str(tmp_path / name) for name in ('l.db', 'f.db'))
    for path in (leader_path, follower_path):
        with sqlite3.connect(path) as db:
            db.executescript(schema)
            if path == leader_path:
                db.executescript('''
                    INSERT INTO records VALUES ('t','a',NULL,2,1);
                    INSERT INTO events VALUES (1,'t','a','CREATE','{}',1);
                    INSERT INTO events VALUES (2,'t','a','DELETE',NULL,2);
                    INSERT INTO replication_progress VALUES (1,0);
                ''')
            else:
                db.executescript('''
                    INSERT INTO records VALUES ('t','a','{}',1,0);
                    INSERT INTO replication_progress VALUES (1,1);
                ''')
    leader = SQLiteStore(leader_path, 'shard-2')
    follower = SQLiteStore(follower_path, 'shard-2')
    before = leader.read_events()
    assert [e['timestamp_ns'] for e in before['events']] == [1, 2]
    assert all(e['timestamp_legacy'] and e['origin'] == 'shard-2' for e in before['events'])
    assert leader.read_events(0, 1, telemetry=True)['lag']['seconds'] is None
    assert follower.replication_offset() == 1
    assert follower.apply_events(leader.read_events(1)['events']) == 2
    assert follower.read_state('t', 'a') == leader.read_state('t', 'a')
    assert follower.read_state('t', 'a')['deleted']
    assert SQLiteStore(leader_path, 'shard-2').read_events() == before
    assert SQLiteStore(follower_path, 'shard-2').replication_offset() == 2
    event = leader.mutate('t', 'a', 'CREATE', {})
    assert event['sequence'] == 3 and event['version'] == 3 and not event['timestamp_legacy']
    assert event['timestamp_ns'] > 2


def test_metadata_survives_repair_replay_and_restart(tmp_path):
    leader = SQLiteStore(str(tmp_path / 'l.db'), 'shard-2')
    follower = SQLiteStore(str(tmp_path / 'f.db'), 'shard-2')
    first = leader.mutate('t', 'a', 'CREATE', {})
    second = leader.mutate('t', 'a', 'DELETE')
    assert follower.apply_events([first]) == 1
    assert follower.repair_state('t', 'a', leader.read_state('t', 'a'))
    assert follower.replication_offset() == 1
    assert follower.apply_events([second]) == 2
    assert SQLiteStore(follower.path, 'shard-2').read_state('t', 'a') == leader.read_state('t', 'a')


@pytest.mark.parametrize('bad', [{'timestamp_ns': True}, {'timestamp_ns': 0}, {'origin': ''},
                                 {'timestamp_legacy': True}, {'timestamp_ns': 2**63}])
def test_invalid_timestamp_does_not_advance_offset(tmp_path, bad):
    leader = SQLiteStore(str(tmp_path / 'l.db'))
    follower = SQLiteStore(str(tmp_path / 'f.db'))
    event = leader.mutate('t', 'a', 'CREATE', {})
    with pytest.raises(ValueError):
        follower.apply_events([{**event, **bad}])
    assert follower.replication_offset() == 0
    assert follower.read_state('t', 'a')['version'] == 0
    with pytest.raises(ValidationError):
        ReplicaState.model_validate({**leader.read_state('t', 'a'), **bad})


def test_missing_state_has_no_timestamp(tmp_path):
    store = SQLiteStore(str(tmp_path / 'db'))
    missing = ReplicaState.model_validate(store.read_state('t', 'missing'))
    assert missing.version == missing.timestamp_ns == 0
    assert missing.origin == '' and not missing.timestamp_legacy
