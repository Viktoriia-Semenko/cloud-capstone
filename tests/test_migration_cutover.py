import asyncio
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from coordinator import main as coordinator
from coordinator.hash_ring import ConsistentHashRing
from shard import main as shard_api
from shard.storage import SQLiteStore, StaleGeneration

TOKEN = {'X-Migration-Token': 'test-token'}


@pytest.fixture
def cluster(monkeypatch, tmp_path):
    monkeypatch.setenv('EXPECTED_SHARDS', 'shard-1,shard-2')
    monkeypatch.setenv('STAGED_SHARDS', 'shard-3')
    monkeypatch.setenv('COORDINATOR_DB_PATH', str(tmp_path / 'topology.db'))
    monkeypatch.setenv('MIGRATION_TOKEN', 'test-token')
    coordinator.clear_runtime_topology()
    stores = {host: SQLiteStore(str(tmp_path / f'{host}.db'), s)
              for s in ('shard-1', 'shard-2', 'shard-3')
              for host in (s, s+'-follower-1', s+'-follower-2')}
    old, new = ConsistentHashRing(), ConsistentHashRing()
    for s in ('shard-1', 'shard-2', 'shard-3'):
        new.add_shard(s)
        if s != 'shard-3':
            old.add_shard(s)
    yield stores, old, new
    coordinator.clear_runtime_topology()


def register(client):
    for s in ('shard-1', 'shard-2', 'shard-3'):
        for suffix in ('leader', 'follower-1', 'follower-2'):
            host = s if suffix == 'leader' else s+'-'+suffix
            assert client.post('/shards/register', json={'shard_id': s, 'replica_id': s+'-'+suffix,
                'role': 'leader' if suffix == 'leader' else 'follower',
                'url': f'http://{host}:{8000 + int(s[-1])}'}).status_code == 201


def wait(client, status):
    for _ in range(500):
        state = client.get('/shards/topology').json()
        if state['migration']['status'] == status:
            return state
        if state['migration']['status'] == 'aborted':
            pytest.fail(str(state))
        time.sleep(.01)
    pytest.fail(str(state))


def start(client, action='add'):
    response = client.post('/shards/migrations', headers=TOKEN, json={'shard_id': 'shard-3', 'action': action})
    assert response.status_code == 202, response.text
    return response.json()['id']


def finalize(client, job_id):
    path = f'/shards/migrations/{job_id}/finalize'
    for _ in range(100):
        response = client.post(path, headers=TOKEN)
        if response.status_code == 202:
            return
        assert response.json()['detail'] == 'Migration worker still running', response.text
        time.sleep(.01)
    pytest.fail('Seed worker did not exit')


def fake_network(monkeypatch, stores, *, corrupt=False, fail_fence=None, pause_fence=None):
    """Real storage/replication logic with in-memory HTTP transport; no Docker claims."""
    def sync(host):
        leader = stores[host]
        for suffix in ('-follower-1', '-follower-2'):
            follower = stores[host+suffix]
            while follower.replication_offset() < leader.latest_sequence():
                follower.apply_events(leader.read_events(follower.replication_offset())['events'])

    def handle(request):
        host, path = request.url.host, request.url.path
        s = host[:7]
        store = stores[host]
        role = 'leader' if host == s else 'follower'
        identity = {'shard_id': s, 'replica_id': s+'-leader' if role == 'leader' else host, 'role': role}
        if path == '/health':
            return httpx.Response(200, json={'status': 'ok', **identity})
        if path == '/ready':
            return httpx.Response(200, json={'status': 'ready'})
        if path == '/internal/replication/status':
            return httpx.Response(200, json={**identity, 'last_offset': store.latest_sequence()})
        if path == '/internal/replication/log':
            return httpx.Response(200, json=store.read_events(int(request.url.params['after']), int(request.url.params['limit'])))
        if path == '/internal/migration/scan':
            assert request.headers['X-Migration-Token'] == 'test-token'
            p = request.url.params
            cursor = (p['after_table'], p['after_key']) if 'after_table' in p else None
            return httpx.Response(200, json=store.scan_states(cursor, int(p['limit'])))
        if path == '/internal/migration/import':
            body = json.loads(request.content)
            result = store.import_state(body['table'], body['state'])
            sync(host)
            return httpx.Response(200, json=result)
        if path == '/internal/migration/fence':
            assert request.headers['X-Migration-Token'] == 'test-token'
            body = json.loads(request.content)
            if host == fail_fence and not body['rollback']:
                return httpx.Response(503)
            try:
                epoch = store.fence_generation(body['source_generation'], body['job_id'], rollback=body['rollback'])
            except StaleGeneration:
                return httpx.Response(409)
            return httpx.Response(200, json={'generation': epoch})
        if path.startswith('/internal/tables/'):
            parts = path.split('/')
            table = parts[3]
            if path.endswith('/state'):
                state = store.read_state(table, parts[5])
                if corrupt and host == 'shard-3-follower-2' and state['version'] > 0 and not state['deleted']:
                    state['value'] = {'corrupt': True}
                return httpx.Response(200, json=state)
            if request.method in {'POST', 'PUT', 'DELETE'}:
                assert request.headers['X-Migration-Token'] == 'test-token'
                generation = int(request.headers['X-Ring-Generation'])
                body = json.loads(request.content) if request.content else {}
                key = body['key'] if request.method == 'POST' else parts[5]
                op = {'POST': 'CREATE', 'PUT': 'UPDATE', 'DELETE': 'DELETE'}[request.method]
                try:
                    event = store.mutate(table, key, op, body.get('value'), generation)
                except StaleGeneration:
                    return httpx.Response(503, json={'detail': 'Write fenced'})
                sync(host)
                if op == 'DELETE':
                    return httpx.Response(204)
                return httpx.Response(201 if op == 'CREATE' else 200, json={'key': key, 'value': event['value']})
        raise AssertionError((request.method, host, path))
    async def async_handle(request):
        if pause_fence is not None and request.url.path == '/internal/migration/fence' and not json.loads(request.content)['rollback']:
            entered, release = pause_fence
            entered.set()
            while not release.is_set():
                await asyncio.sleep(.005)
        return handle(request)

    factory = lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(async_handle), **kw)
    monkeypatch.setattr(coordinator, 'traced_client', factory)
    monkeypatch.setattr('coordinator.quorum.traced_client', factory)


def test_generation_fence_atomic_persistent_and_cas(tmp_path):
    path = str(tmp_path / 'leader.db')
    store = SQLiteStore(path)
    store.mutate('t', 'k', 'CREATE', {}, 1)
    assert store.fence_generation(1, 'job') == 2
    assert SQLiteStore(path).write_generation() == 2
    with pytest.raises(StaleGeneration):
        store.mutate('t', 'k', 'UPDATE', {'stale': True}, 1)
    assert store.latest_sequence() == 1
    assert store.fence_generation(1, 'job', rollback=True) == 1
    with pytest.raises(StaleGeneration):
        store.fence_generation(1, 'job')  # delayed fence after rollback
    assert store.fence_generation(1, 'next') == 2
    with pytest.raises(StaleGeneration):
        store.fence_generation(1, 'job', rollback=True)
    assert store.mutate('t', 'k', 'UPDATE', {'fresh': True}, 2)['version'] == 2


def test_shard_write_fence_http(monkeypatch, tmp_path):
    monkeypatch.setenv('SHARD_DB_PATH', str(tmp_path / 'leader.db'))
    monkeypatch.setenv('MIGRATION_TOKEN', 'test-token')
    monkeypatch.setenv('WRITE_QUORUM', '1')
    monkeypatch.setattr(shard_api, 'REPLICA_ROLE', 'leader')
    client = TestClient(shard_api.app)
    path = '/internal/tables/t/records'
    payload = {'key': 'k', 'value': {}}
    assert client.post(path, json=payload).status_code == 403
    assert client.post(path, json=payload, headers=TOKEN).status_code == 409
    assert client.post(path, json=payload, headers={**TOKEN, 'X-Ring-Generation': '1'}).status_code == 201
    fence = {'source_generation': 1, 'job_id': 'job'}
    assert client.post('/internal/migration/fence', json=fence).status_code == 403
    assert client.post('/internal/migration/fence', json=fence, headers=TOKEN).json() == {'generation': 2}
    assert client.put(path+'/k', json={'value': {}}, headers={**TOKEN, 'X-Ring-Generation': '1'}).status_code == 503
    assert client.put(path+'/k', json={'value': {'n': 2}}, headers={**TOKEN, 'X-Ring-Generation': '2'}).status_code == 200


def test_full_roundtrip_final_replay_distribution_restart(cluster, monkeypatch):
    stores, old, new = cluster
    fake_network(monkeypatch, stores)
    moved = [str(i) for i in range(100) if new.get_shard('t', str(i)) == 'shard-3'][:3]
    fixed = next(str(i) for i in range(100) if new.get_shard('t', str(i)) != 'shard-3')
    changed, deleted, created = moved
    with TestClient(coordinator.app) as client:
        register(client)
        assert client.post('/tables', json={'name': 't', 'partition_key': 'id'}).status_code == 201
        path = '/tables/t/records'
        for k in (changed, deleted, fixed):
            assert client.post(path, json={'key': k, 'value': {'n': 1}}).status_code == 201
        assert client.get('/shards/distribution', params={'table': 't'}, headers=TOKEN).json()['total_live_records'] == 3
        assert len(client.get('/internal/monitoring/targets').json()) == 6
        job = start(client)
        wait(client, 'prepared')
        assert client.get('/replica-sets').json()['hash_positions'] == 200
        assert start_conflict(client) == 409
        assert client.put(f'{path}/{changed}', json={'value': {'n': 2}}).status_code == 200
        assert client.delete(f'{path}/{deleted}').status_code == 204
        assert client.post(path, json={'key': created, 'value': {'n': 3}}).status_code == 201
        assert client.post(f'/shards/migrations/{job}/finalize').status_code == 403
        finalize(client, job)
        state = wait(client, 'committed')
        assert state['generation'] == 2 and state['migration']['progress']['verified_keys'] == 3
        assert state['migration']['progress']['write_fence_ms_before_commit'] >= 0
        assert client.get('/replica-sets').json()['hash_positions'] == 300
        assert len(client.get('/internal/monitoring/targets').json()) == 9
        for k in moved:
            assert all(stores[h].read_state('t', k) == stores['shard-3'].read_state('t', k)
                       for h in ('shard-3-follower-1', 'shard-3-follower-2'))
        assert stores['shard-3'].read_state('t', deleted)['deleted']
        assert client.get(f'{path}/{changed}').json()['value'] == {'n': 2}
        assert client.put(f'{path}/{changed}', json={'value': {'n': 4}}).status_code == 200
        distribution = client.get('/shards/distribution', params={'table': 't'}, headers=TOKEN).json()
        assert distribution['live_records']['shard-3'] == 2 and distribution['total_live_records'] == 3
        assert sum(distribution['physical_live_records'].values()) > 3
        assert client.get('/shards/distribution').status_code == 403
        job = start(client, 'remove')
        wait(client, 'prepared')
        assert client.put(f'{path}/{changed}', json={'value': {'n': 5}}).status_code == 200
        finalize(client, job)
        state = wait(client, 'committed')
        assert state['generation'] == 3 and state['active_shards'] == ['shard-1', 'shard-2']
        assert client.get('/replica-sets').json()['hash_positions'] == 200
        assert len(client.get('/internal/monitoring/targets').json()) == 6
        assert stores[old.get_shard('t', changed)].read_state('t', changed)['value'] == {'n': 5}
        assert client.get(f'{path}/{deleted}').status_code == 404
        assert client.get(f'{path}/{created}').json()['value'] == {'n': 3}
        assert client.put(f'{path}/{changed}', json={'value': {'n': 6}}).status_code == 200
    with TestClient(coordinator.app) as client:
        assert client.get('/shards/topology').json()['generation'] == 3
        assert client.get(f'{path}/{changed}').json()['value'] == {'n': 6}
        assert len(client.get('/internal/monitoring/targets').json()) == 6
        # A second scale-out with retained shard-3 copies must converge too.
        job = start(client)
        wait(client, 'prepared')
        finalize(client, job)
        assert wait(client, 'committed')['generation'] == 4
        assert client.get(f'{path}/{changed}').json()['value'] == {'n': 6}


def start_conflict(client):
    return client.post('/shards/migrations', headers=TOKEN, json={'shard_id': 'shard-3'}).status_code


@pytest.mark.parametrize('corrupt,fail_fence', [(True, None), (False, 'shard-2')])
def test_failed_verification_or_fence_preserves_old_ring(cluster, monkeypatch, corrupt, fail_fence):
    stores, old, new = cluster
    fake_network(monkeypatch, stores, corrupt=corrupt, fail_fence=fail_fence)
    k = next(str(i) for i in range(100) if new.get_shard('t', str(i)) == 'shard-3')
    with TestClient(coordinator.app) as client:
        register(client)
        assert client.post('/tables', json={'name': 't', 'partition_key': 'id'}).status_code == 201
        assert client.post('/tables/t/records', json={'key': k, 'value': {}}).status_code == 201
        job = start(client)
        wait(client, 'prepared')
        finalize(client, job)
        for _ in range(500):
            state = client.get('/shards/topology').json()
            if state['migration'].get('fences_restored'):
                break
            time.sleep(.01)
        assert state['migration']['status'] == 'aborted' and state['migration']['fences_restored']
        assert state['generation'] == 1
        assert all(stores[s].write_generation() == 1 for s in ('shard-1', 'shard-2', 'shard-3'))
        assert client.put('/tables/t/records/'+k, json={'value': {'n': 2}}).status_code == 200


def test_recover_interrupted_durable_fences(cluster, monkeypatch):
    stores, _, _ = cluster
    fake_network(monkeypatch, stores)
    with TestClient(coordinator.app) as client:
        register(client)
        job = start(client)
        wait(client, 'prepared')
        coordinator.topology_store.begin_finalization(job)
        stores['shard-1'].fence_generation(1, job)
    with TestClient(coordinator.app) as client:
        assert client.get('/shards/topology').json()['migration']['status'] == 'aborted'
        assert start_conflict(client) == 409
        assert client.post(f'/shards/migrations/{job}/recover', headers=TOKEN).status_code == 200
        assert stores['shard-1'].write_generation() == 1
        assert start(client)
        wait(client, 'prepared')


def test_public_write_fence_keeps_old_reads_available(cluster, monkeypatch):
    stores, old, new = cluster
    entered, release = threading.Event(), threading.Event()
    fake_network(monkeypatch, stores, pause_fence=(entered, release))
    key = next(str(i) for i in range(100) if new.get_shard('t', str(i)) == 'shard-3')
    with TestClient(coordinator.app) as client:
        register(client)
        assert client.post('/tables', json={'name': 't', 'partition_key': 'id'}).status_code == 201
        assert client.post('/tables/t/records', json={'key': key, 'value': {'n': 1}}).status_code == 201
        job = start(client)
        wait(client, 'prepared')
        with pytest.raises(ValueError):
            coordinator.topology_store.commit_migration(job)
        finalize(client, job)
        try:
            assert entered.wait(2)
            assert client.get('/shards/topology').json()['generation'] == 1
            result = client.get('/tables/t/records/'+key)
            assert result.status_code == 200 and result.json()['value'] == {'n': 1}
            rejected = client.put('/tables/t/records/'+key, json={'value': {'n': 2}})
            assert rejected.status_code == 503 and rejected.headers['Retry-After'] == '1'
        finally:
            release.set()
        assert wait(client, 'committed')['generation'] == 2
        assert client.put('/tables/t/records/'+key, json={'value': {'n': 2}}).status_code == 200
