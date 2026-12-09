"""Local full-cycle demo; run from the coordinator container, all groups up."""
import json
import os
import time
import uuid

import httpx
from coordinator.hash_ring import ConsistentHashRing


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    token = os.environ.get('MIGRATION_TOKEN')
    check(token, 'MIGRATION_TOKEN required inside coordinator')
    with httpx.Client(base_url='http://127.0.0.1:8000', timeout=70, trust_env=False,
                      headers={'X-Migration-Token': token}) as client:
        def request(method, path, expected=200, **kwargs):
            response = client.request(method, path, **kwargs)
            check(response.status_code == expected, f'{method} {path}: {response.status_code} {response.text}')
            return response.json() if response.content else None

        def topology():
            return request('GET', '/shards/topology')

        def wait(job_id, status, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                state = topology()
                job = state['migration']
                check(job and job['id'] == job_id, 'Migration identity changed')
                check(job['status'] != 'aborted', f'Migration aborted: {job}')
                if job['status'] == status:
                    print(f'PASS: {status} {json.dumps(job["progress"])}', flush=True)
                    return state
                time.sleep(1)
            raise RuntimeError(f'Migration did not reach {status}; inspect topology')

        def start(action):
            job = request('POST', '/shards/migrations', 202, json={'shard_id': 'shard-3', 'action': action})
            print(f'Start {action}: {job["id"]}', flush=True)
            return job['id']

        def finalize(job_id):
            # A prepared state may be persisted just before its task exits.
            deadline = time.monotonic() + 5
            while True:
                response = client.post(f'/shards/migrations/{job_id}/finalize')
                if response.status_code == 202:
                    break
                if (response.status_code != 409 or response.json().get('detail') != 'Migration worker still running'
                        or time.monotonic() >= deadline):
                    raise RuntimeError(f'Finalize: {response.status_code} {response.text}')
                time.sleep(.1)
            return wait(job_id, 'committed', 150)

        check(request('GET', '/quorum')['R'] == 3, 'Demo requires READ_QUORUM=3')
        initial = topology()
        check(initial['active_shards'] == ['shard-1', 'shard-2'], 'Start with two active shards')
        check(request('GET', '/shards/candidate/shard-3')['status'] == 'eligible', 'Shard 3 not eligible')
        table = 'm5_cycle_' + uuid.uuid4().hex[:12]
        print(f'Demo table: {table}', flush=True)
        request('POST', '/tables', 201, json={'name': table, 'partition_key': 'id'})
        path = f'/tables/{table}/records'
        expected = {}
        old, new = ConsistentHashRing(), ConsistentHashRing()
        for shard in initial['active_shards']:
            old.add_shard(shard)
            new.add_shard(shard)
        new.add_shard('shard-3')

        def create(key, value):
            request('POST', path, 201, json={'key': key, 'value': value})
            expected[key] = value

        def update(key, value):
            request('PUT', f'{path}/{key}', json={'value': value})
            expected[key] = value

        def delete(key):
            request('DELETE', f'{path}/{key}', 204)
            expected[key] = None

        def verify(ring, label, generation):
            state = topology()
            check(state['generation'] == generation, 'Unexpected generation')
            groups = request('GET', '/replica-sets')['replica_sets']
            owners = {s: 0 for s in state['active_shards']}
            tombstones = dict(owners)
            for key, value in expected.items():
                owner = ring.get_shard(table, key)
                result = client.get(f'{path}/{key}')
                check(result.status_code == (404 if value is None else 200), f'Wrong status for {key}')
                replicas = result.headers.get('X-Quorum-Replicas', '').split(',')
                check(set(replicas) == {m['replica_id'] for m in groups[owner]}, f'Wrong quorum owner for {key}')
                if value is None:
                    tombstones[owner] += 1
                    check(int(result.headers.get('X-Record-Version', '0')) > 0, f'Missing tombstone {key}')
                else:
                    owners[owner] += 1
                    check(result.json()['value'] == value, f'Wrong value for {key}')
            distribution = request('GET', '/shards/distribution', params={'table': table})
            check(distribution['generation'] == generation and distribution['live_records'] == owners
                  and distribution['tombstones'] == tombstones, f'Unexpected distribution: {distribution}')
            print(f'PASS: {label} generation={generation} checked={len(expected)} distribution={json.dumps(distribution)}', flush=True)

        # Ensure at least three keys move, even in the unlikely event the first 40 don't.
        moved = []
        i = 0
        while i < 40 or len(moved) < 3:
            i += 1
            check(i <= 200, 'Unable to select demo keys')
            key = f'record-{i}'
            create(key, {'n': i})
            if new.get_shard(table, key) == 'shard-3':
                moved.append(key)
        delete(moved[0])
        verify(old, 'before scale-out', initial['generation'])
        job = start('add')
        wait(job, 'prepared', 920)
        # Changes AFTER seed replay must be included by final replay.
        update(moved[1], {'phase': 'after-prepared'})
        delete(moved[2])
        extra = next(f'late-{i}' for i in range(200) if new.get_shard(table, f'late-{i}') == 'shard-3')
        create(extra, {'phase': 'after-prepared-create'})
        finalize(job)
        verify(new, 'after scale-out', initial['generation'] + 1)
        update(moved[1], {'phase': 'written-on-shard-3'})
        verify(new, 'write on new owner', initial['generation'] + 1)
        job = start('remove')
        wait(job, 'prepared', 920)
        update(moved[1], {'phase': 'after-scale-in-prepared'})
        finalize(job)
        verify(old, 'after scale-in', initial['generation'] + 2)
        update(moved[1], {'phase': 'written-on-returned-owner'})
        verify(old, 'write after scale-in', initial['generation'] + 2)
        print('PASS: full 2 -> 3 -> 2 cycle; safe to stop shard-3 containers, retain volumes', flush=True)


if __name__ == '__main__':
    main()
