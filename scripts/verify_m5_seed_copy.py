"""Run inside coordinator after a prepared seed copy of a fresh, quiescent demo table."""
import json
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from coordinator.hash_ring import ConsistentHashRing


def get(url):
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def check(condition, message):
    if not condition:
        raise SystemExit('FAIL: ' + message)


def main(table, count):
    base = 'http://coordinator:8000'
    topology = get(base + '/shards/topology')
    job = topology['migration']
    check(job and job['status'] == 'prepared', 'migration has not prepared')
    check(topology['generation'] == job['source_generation'], 'source generation changed')
    old, new = ConsistentHashRing(), ConsistentHashRing()
    for shard in topology['active_shards']:
        old.add_shard(shard)
    for shard in job['candidate_shards']:
        new.add_shard(shard)
    check(set(job['candidate_shards']) - set(topology['active_shards']) == {'shard-3'}, 'expected scale-out to shard-3')
    groups = get(base + '/replica-sets')['replica_sets']
    dest = groups['shard-3']
    check(len(dest) == 3, 'destination requires three replicas')
    moved = unchanged = tombstones = 0
    for i in range(1, count + 1):
        key = f'record-{i}'
        path = f'/tables/{quote(table, safe="")}/records/{quote(key, safe="")}'
        state_path = '/internal' + path + '/state'
        owner = old.get_shard(table, key)
        leader = next(m for m in groups[owner] if m['role'] == 'leader')
        source = get(leader['url'] + state_path)
        check(source['version'] > 0, f'{key}: source missing')
        changed = new.get_shard(table, key) != owner
        for replica in dest:
            state = get(replica['url'] + state_path)
            check(state == source if changed else state['version'] == 0,
                  f'{key}: unexpected state at {replica["replica_id"]}')
        try:
            public = get(base + path)
            check(not source['deleted'] and public['value'] == source['value'], f'{key}: public value mismatch')
        except HTTPError as exc:
            check(source['deleted'] and exc.code == 404, f'{key}: unexpected HTTP {exc.code}')
        if changed:
            moved += 1
            tombstones += int(source['deleted'])
        else:
            unchanged += 1
    check(moved > 0, 'no keys moved; use a larger demo')
    print(f'PASS: {moved} moved keys match all 3 destination replicas')
    print(f'PASS: {unchanged} unchanged keys absent from destination')
    print(f'PASS: {tombstones} moved tombstones preserved')
    print(f'PASS: {count} public API records checked on source generation {topology["generation"]}')


if __name__ == '__main__':
    main(sys.argv[1], int(sys.argv[2]))
