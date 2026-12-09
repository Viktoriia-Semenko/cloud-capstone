import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import time

import httpx
from ops.telemetry import COORD


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--table', required=True)
    parser.add_argument('--seed', action='store_true')
    parser.add_argument('--threads', type=int, default=1)
    parser.add_argument('--seconds', type=int, default=60)
    parser.add_argument('--delay', type=float, default=.3, help='per-thread delay in seconds')
    args = parser.parse_args()
    if not 1 <= args.threads <= 64 or not 1 <= args.seconds <= 3600 or args.delay < 0:
        parser.error('invalid workload parameters')
    path = f'/tables/{args.table}/records'
    with httpx.Client(base_url=COORD, timeout=10, trust_env=False) as client:
        if args.seed:
            client.post('/tables', json={'name': args.table, 'partition_key': 'id'}).raise_for_status()
            for i in range(40):
                client.post(path, json={'key': f'k{i}', 'value': {'n': i}}).raise_for_status()
            print(f'Seeded {args.table}: 40 records', flush=True)
            return
        def worker(index, end):
            counts = Counter()
            n = index
            while time.monotonic() < end:
                try:
                    r = client.get(f'{path}/k{n % 40}')
                    counts[f'http_{r.status_code}'] += 1
                    if r.status_code == 200:
                        owners = {v.split('-follower-')[0].removesuffix('-leader') for v in r.headers.get('X-Quorum-Replicas', '').split(',') if v}
                        for owner in owners:
                            counts[f'reads_{owner}'] += 1
                except httpx.HTTPError:
                    counts['transport_error'] += 1
                n += 1
                if args.delay:
                    time.sleep(args.delay)
            return counts
        end = time.monotonic() + args.seconds
        with ThreadPoolExecutor(max_workers=args.threads) as pool:
            counts = sum(pool.map(lambda i: worker(i, end), range(args.threads)), Counter())
        print(json.dumps(dict(counts), indent=2))


if __name__ == '__main__':
    main()
