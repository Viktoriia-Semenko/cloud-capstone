import time

import httpx
import pytest
from fastapi.testclient import TestClient

from coordinator import main as coordinator
from coordinator.hash_ring import ConsistentHashRing
from shard.storage import SQLiteStore


@pytest.fixture
def cluster(monkeypatch, tmp_path):
    monkeypatch.setenv('EXPECTED_SHARDS', 'shard-1,shard-2')
    monkeypatch.setenv('STAGED_SHARDS', 'shard-3')
    monkeypatch.setenv('COORDINATOR_DB_PATH', str(tmp_path / 'coordinator.db'))
    monkeypatch.setenv('MIGRATION_TOKEN', 'test-token')
    stores = {s: SQLiteStore(str(tmp_path / f'{s}.db'), s)
              for s in ('shard-1', 'shard-2', 'shard-3')}
    new = ConsistentHashRing()
    old = ConsistentHashRing()
    for s in stores:
        new.add_shard(s)
        if s != 'shard-3':
            old.add_shard(s)
    yield stores, old, new
    coordinator.clear_runtime_topology()


def register(client):
    for shard in ('shard-1', 'shard-2', 'shard-3'):
        for suffix in ('leader', 'follower-1', 'follower-2'):
            host = shard if suffix == 'leader' else f'{shard}-{suffix}'
            response = client.post('/shards/register', json={'shard_id': shard,
                'replica_id': f'{shard}-{suffix}', 'role': 'leader' if suffix == 'leader' else 'follower',
                'url': f'http://{host}:{8000 + int(shard[-1])}'})
            assert response.status_code == 201


HEADERS = {'X-Migration-Token': 'test-token'}


def start(client):
    return client.post('/shards/migrations', json={'shard_id': 'shard-3'}, headers=HEADERS)


def finished(client):
    for _ in range(200):
        state = client.get('/shards/topology').json()
        if state['migration']['status'] != 'copying':
            return state
        time.sleep(.01)
    pytest.fail('Migration did not finish')


def install_transport(monkeypatch, stores, *, after_scan=None, fail_import=False, gap=False):
    transfers = []
    changed = False

    def response(request):
        nonlocal changed
        host = request.url.host
        path = request.url.path
        if path == '/health':
            return httpx.Response(200, json={'status': 'ok', 'shard_id': 'shard-3',
                'replica_id': 'shard-3-leader' if host == 'shard-3' else host,
                'role': 'leader' if host == 'shard-3' else 'follower'})
        if path == '/ready':
            return httpx.Response(200, json={'status': 'ready'})
        assert request.headers['X-Migration-Token'] == 'test-token'
        store = stores[host]
        if path == '/internal/replication/status':
            return httpx.Response(200, json={'role': 'leader', 'replica_id': host+'-leader',
                                             'last_offset': store.latest_sequence()})
        if path == '/internal/migration/scan':
            params = request.url.params
            cursor = (params['after_table'], params['after_key']) if 'after_table' in params else None
            page = store.scan_states(cursor, int(params['limit']))
            if not changed and host == 'shard-1' and after_scan:
                changed = True
                after_scan()
            return httpx.Response(200, json=page)
        if path == '/internal/replication/log':
            page = store.read_events(int(request.url.params['after']), int(request.url.params['limit']))
            if gap and page['events']:
                page['events'][0]['sequence'] += 1
            return httpx.Response(200, json=page)
        if path == '/internal/migration/import':
            import json
            body = json.loads(request.content)
            transfers.append((host, body['table'], body['state']['key']))
            if fail_import:
                return httpx.Response(503, json={'detail': 'durability unconfirmed'})
            return httpx.Response(200, json=store.import_state(body['table'], body['state']))
        raise AssertionError(path)

    monkeypatch.setattr(coordinator, 'traced_client', lambda **kw:
                        httpx.AsyncClient(transport=httpx.MockTransport(response), **kw))
    return transfers


def test_background_copy_only_moves_owned_keys_and_replays_updates_and_deletes(cluster, monkeypatch):
    stores, old, new = cluster
    keys = [f'k-{i:03}' for i in range(150)]
    moved = [k for k in keys if old.get_shard('t', k) != new.get_shard('t', k)]
    source1 = [k for k in moved if old.get_shard('t', k) == 'shard-1']
    updated, deleted, inserted = source1[:3]
    for k in keys:
        if k != inserted:
            stores[old.get_shard('t', k)].mutate('t', k, 'CREATE', {'n': 1})
    # A retained copy on a non-owner must not be considered authoritative.
    wrong_source = 'shard-2'
    stores[wrong_source].mutate('t', updated, 'CREATE', {'wrong': True})

    def concurrent_changes():
        stores['shard-1'].mutate('t', updated, 'UPDATE', {'n': 2})
        stores['shard-1'].mutate('t', deleted, 'DELETE')
        stores['shard-1'].mutate('t', inserted, 'CREATE', {'new': True})

    transfers = install_transport(monkeypatch, stores, after_scan=concurrent_changes)
    with TestClient(coordinator.app) as client:
        register(client)
        assert start(client).status_code == 202
        state = finished(client)
        assert state['migration']['status'] == 'prepared', state
        assert state['generation'] == 1
        assert client.get('/replica-sets').json()['hash_positions'] == 200
        progress = state['migration']['progress']
        assert progress['replay_events'] == progress['replay_transfers'] == 3
        assert progress['offsets'] == progress['replay_targets']
        assert set(transfers) == {('shard-3', 't', k) for k in moved}
        for k in keys:
            original = stores[old.get_shard('t', k)].read_state('t', k)
            dest = stores['shard-3'].read_state('t', k)
            if k in moved:
                assert original == dest
            else:
                assert dest['version'] == 0
        assert stores['shard-3'].read_state('t', deleted)['deleted']
        assert stores['shard-3'].read_state('t', updated)['value'] == {'n': 2}
    with TestClient(coordinator.app) as client:
        assert client.get('/shards/topology').json()['migration']['status'] == 'aborted'
        assert client.get('/replica-sets').json()['hash_positions'] == 200


@pytest.mark.parametrize('fail_import,gap', [(True, False), (False, True)])
def test_failure_never_publishes_ring(cluster, monkeypatch, fail_import, gap):
    stores, old, new = cluster
    key = next(str(i) for i in range(1000) if old.get_shard('t', str(i)) == 'shard-1'
               and new.get_shard('t', str(i)) == 'shard-3')
    stores['shard-1'].mutate('t', key, 'CREATE', {})
    install_transport(monkeypatch, stores, fail_import=fail_import, gap=gap,
                      after_scan=lambda: stores['shard-1'].mutate('t', key, 'UPDATE', {'n': 2}))
    with TestClient(coordinator.app) as client:
        register(client)
        assert start(client).status_code == 202
        state = finished(client)
        assert state['migration']['status'] == 'aborted'
        assert state['generation'] == 1
        assert client.get('/replica-sets').json()['hash_positions'] == 200
        assert stores['shard-1'].read_state('t', key)['value'] == {'n': 2}


def test_start_requires_token_and_ready_candidate(cluster, monkeypatch):
    with TestClient(coordinator.app) as client:
        for headers in ({}, {'X-Migration-Token': 'wrong'}):
            assert client.post('/shards/migrations', json={'shard_id': 'shard-3'}, headers=headers).status_code == 403
        assert start(client).status_code == 503  # Initial topology not registered.
        assert client.get('/shards/topology').json()['migration'] is None
