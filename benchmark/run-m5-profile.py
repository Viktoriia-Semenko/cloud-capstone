#!/usr/bin/env python3
import argparse
import csv
import datetime as dt
import json
import math
from pathlib import Path
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'benchmark/ycsb-binding'

PROFILES = {
    'gradual': [('low', 1, 3, 90), ('medium', 8, 30, 90),
                ('high', 32, 0, 180), ('recovery', 1, 3, 240)],
    'spike': [('low', 1, 3, 90), ('spike', 48, 0, 120),
              ('recovery', 1, 3, 240)],
    'sustained': [('low', 1, 3, 90), ('high', 32, 0, 300),
                  ('recovery', 1, 3, 240)],
}
BASE = 'job="capstone-coordinator",traffic="crud"'
QUERIES = {
    **{f'p{q}_ms': f'1000 * histogram_quantile({q/100}, sum by (le) (rate(capstone_http_request_duration_seconds_bucket{{{BASE}}}[1m])))' for q in (50, 95, 99)},
    'throughput_req_s': f'sum(rate(capstone_http_requests_total{{{BASE}}}[1m]))',
    'server_errors_req_s': f'sum(rate(capstone_http_server_errors_total{{{BASE}}}[1m]))',
    'reachable_targets': 'sum(up{job=~"capstone-coordinator|capstone-shards"})',
}


def get(url, params=None):
    if params:
        url += '?' + urlencode(params)
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def scalar(prom, expr, stamp):
    body = get(prom + '/api/v1/query', {'query': expr, 'time': stamp})
    rows = body['data']['result']
    if body['status'] != 'success' or len(rows) != 1:
        raise ValueError('missing or ambiguous Prometheus result')
    value = float(rows[0]['value'][1])
    if not math.isfinite(value):
        raise ValueError('non-finite Prometheus result')
    return value


def sample(args, writer, stream, start, phase):
    stamp = time.time()
    row = {'utc': dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat(),
           'elapsed_s': round(time.monotonic() - start, 2), 'phase': phase}
    errors = []
    try:
        topology = get(args.url + '/shards/topology')
        row.update(generation=topology['generation'], active_shards=len(topology['active_shards']),
                   expected_nodes=1 + 3 * len(topology['active_shards']),
                   migration=(topology.get('migration') or {}).get('status', 'idle'))
    except Exception as exc:
        errors.append('topology:' + type(exc).__name__)
    for name, expression in QUERIES.items():
        try:
            row[name] = scalar(args.prom, expression, stamp)
        except Exception as exc:
            errors.append(name + ':' + type(exc).__name__)
    row['missing_metrics'] = ';'.join(errors)
    writer.writerow(row)
    stream.flush()
    print(f"{phase}: gen={row.get('generation', '?')} shards={row.get('active_shards', '?')} "
          f"p99={row.get('p99_ms', 'missing')} req/s={row.get('throughput_req_s', 'missing')}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--prom', default='http://127.0.0.1:19090')
    parser.add_argument('--table', required=True, help='existing YCSB Workload A table with 1000 records')
    parser.add_argument('--profile', choices=PROFILES, required=True)
    args = parser.parse_args()
    args.url, args.prom = args.url.rstrip('/'), args.prom.rstrip('/')
    if get(args.url + '/ready').get('status') != 'ready':
        raise SystemExit('Coordinator not ready')
    quorum = get(args.url + '/quorum')
    if quorum != {'N': 3, 'W': 1, 'R': 3}:
        raise SystemExit(f'Unexpected quorum: {quorum}')
    topology = get(args.url + '/shards/topology')
    if topology['active_shards'] != ['shard-1', 'shard-2'] or (topology.get('migration') or {}).get('status', 'idle') not in ('idle', 'committed'):
        raise SystemExit('Start each profile with two active shards and no outstanding migration')
    if scalar(args.prom, QUERIES['reachable_targets'], time.time()) != 7:
        raise SystemExit('Expected seven reachable monitoring targets before starting')
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = ROOT / 'benchmark/results' / f'{stamp}_m5_{args.profile}'
    out.mkdir(parents=True, exist_ok=False)
    print('Results:', out, flush=True)
    subprocess.run(['mvn', '-q', '-f', str(MODULE/'pom.xml'), '-DskipTests', 'package',
                    'dependency:build-classpath', f'-Dmdep.outputFile={MODULE}/target/classpath.txt'], check=True)
    cp = str(MODULE/'target/classes') + ':' + (MODULE/'target/classpath.txt').read_text().strip()
    metadata = {'url': args.url, 'prometheus': args.prom, 'table': args.table, 'quorum': quorum,
                'initial_topology': topology, 'build': get(args.url + '/version'),
                'workload': 'A', 'records': 1000, 'phases': PROFILES[args.profile],
                'ycsb_version': '0.17.0', 'java': subprocess.run(['java','-version'],capture_output=True,text=True,check=True).stderr,
                'note': 'External autoscaler must be running on EC2; verify controller logs separately. Targets are offered rates, not achieved rates.'}
    (out/'environment.json').write_text(json.dumps(metadata, indent=2)+'\n')
    (out/'workload-a.properties').write_text((MODULE/'workloads/workload-a.properties').read_text())
    start = time.monotonic()
    fields = ['utc','elapsed_s','phase','generation','active_shards','expected_nodes','migration',*QUERIES,'missing_metrics']
    results = []
    with (out/'telemetry.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for phase, threads, target, seconds in PROFILES[args.profile]:
            cmd = ['java','-cp',cp,'site.ycsb.Client','-t','-db','edu.kse.capstone.ycsb.CoordinatorDB',
                   '-P',str(MODULE/'workloads/workload-a.properties'),'-p',f'coordinator.url={args.url}',
                   '-p',f'table={args.table}','-p','recordcount=1000','-p','operationcount=10000000',
                   '-p',f'maxexecutiontime={seconds}','-p','status.interval=10','-s','-threads',str(threads),'-target',str(target)]
            phase_start = time.time()
            with (out/f'{phase}-run.txt').open('w') as log:
                process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
                try:
                    while process.poll() is None:
                        tick = time.monotonic()
                        sample(args, writer, stream, start, phase)
                        try:
                            process.wait(timeout=max(.01, 5 - (time.monotonic()-tick)))
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=20)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                rc = process.returncode
            results.append({'phase':phase,'threads':threads,'target':target,'requested_seconds':seconds,
                            'started_epoch':phase_start,'ended_epoch':time.time(),'exit_code':rc})
            (out/'phases.json').write_text(json.dumps(results,indent=2)+'\n')
            if rc:
                raise SystemExit(f'YCSB exited {rc}; inspect {out}/{phase}-run.txt; partial results retained')
            # YCSB return codes in the measured operations are preserved, not treated as a reason to discard a run.
            for line in (out/f'{phase}-run.txt').read_text(errors='replace').splitlines():
                if line.startswith(('[OVERALL]', '[READ]', '[UPDATE]')) and any(key in line for key in ('Throughput','RunTime','Operations','99thPercentile','Return=')):
                    print(line)
    (out/'final-topology.json').write_text(json.dumps(get(args.url+'/shards/topology'),indent=2)+'\n')
    print('Saved:',out)


if __name__ == '__main__':
    main()
