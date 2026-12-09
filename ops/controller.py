import argparse
from dataclasses import asdict
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import httpx

from ops.policy import Config, Policy, eligible
from ops.telemetry import COORD, collect, get_json, topology, migration_state

ROOT = Path(__file__).resolve().parents[1]
GROUP = ('shard-3', 'shard-3-follower-1', 'shard-3-follower-2')
MIB = 1024 ** 2


def log(**data):
    print(json.dumps({'timestamp': time.time(), **data}, allow_nan=False), flush=True)


def docker(*args, timeout=60):
    return subprocess.run(['docker', *args], cwd=ROOT, text=True, capture_output=True, check=True, timeout=timeout).stdout


def compose(*args):
    return docker('compose', '--profile', 'scale', *args)


def bytes_used(value):
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*(B|KiB|MiB|GiB|TiB|kB|MB|GB|TB)', value.strip())
    if not match:
        raise ValueError('unknown Docker memory units')
    units = {'B': 1, 'KiB': 1024, 'MiB': MIB, 'GiB': 1024 ** 3, 'TiB': 1024 ** 4,
             'kB': 1000, 'MB': 1000 ** 2, 'GB': 1000 ** 3, 'TB': 1000 ** 4}
    return float(match[1]) * units[match[2]]


def capacity_ok(confirmed):
    if not confirmed:
        return False
    try:
        total = int(docker('info', '--format', '{{.MemTotal}}', timeout=10).strip())
        rows = docker('stats', '--no-stream', '--format', '{{.MemUsage}}', timeout=12).splitlines()
        used = sum(bytes_used(row.split('/')[0]) for row in rows if row.strip())
        return bool(rows) and total - used >= 512 * MIB and shutil.disk_usage(ROOT).free >= 1024 * MIB
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


class Executor:
    def __init__(self, client, token, cfg, capacity):
        self.client, self.cfg, self.capacity = client, cfg, capacity
        self.headers = {'X-Migration-Token': token}

    def post(self, path, **kwargs):
        return self.client.post(COORD + path, headers=self.headers, **kwargs)

    def wait(self, job_id, target, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = topology(self.client)
            job = state.get('migration')
            if not job or job['id'] != job_id or job['status'] == 'aborted':
                raise RuntimeError('migration failed or identity changed')
            if job['status'] == target:
                return state
            time.sleep(1)
        raise RuntimeError('migration timeout')

    def execute(self, action, evidence):
        if action not in ('scale_up', 'scale_down'):
            raise ValueError('unknown action')
        current = collect(self.client)
        if not eligible(current, self.cfg) or current.generation != evidence.generation or current.active != evidence.active:
            raise RuntimeError('preflight evidence changed')
        add = action == 'scale_up'
        if add:
            if len(current.active) != 2 or current.p99_ms <= self.cfg.high or not self.capacity():
                raise RuntimeError('scale-up precondition failed')
            compose('up', '-d', '--no-deps', '--no-build', '--no-recreate', *GROUP)
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if get_json(self.client, COORD + '/shards/candidate/shard-3')['status'] == 'eligible':
                    break
                time.sleep(2)
            else:
                raise RuntimeError('candidate readiness timeout')
        elif len(current.active) != 3 or current.p99_ms >= self.cfg.low:
            raise RuntimeError('scale-down precondition failed')

        current = collect(self.client)
        if (not eligible(current, self.cfg) or current.generation != evidence.generation or current.active != evidence.active
                or (add and current.p99_ms <= self.cfg.high) or (not add and current.p99_ms >= self.cfg.low)):
            raise RuntimeError('topology or threshold changed before migration')
        response = self.post('/shards/migrations', json={'shard_id': 'shard-3', 'action': 'add' if add else 'remove'})
        response.raise_for_status()
        job_id = response.json()['id']
        log(event='migration_started', action=action, job_id=job_id)
        self.wait(job_id, 'prepared', 920)
        deadline = time.monotonic() + 5
        while True:
            response = self.post(f'/shards/migrations/{job_id}/finalize')
            if response.status_code == 202:
                break
            if response.status_code != 409 or response.json().get('detail') != 'Migration worker still running' or time.monotonic() >= deadline:
                raise RuntimeError('finalize rejected')
            time.sleep(.2)
        state = self.wait(job_id, 'committed', 150)
        wanted = ['shard-1', 'shard-2'] + (['shard-3'] if add else [])
        if state['generation'] != evidence.generation + 1 or state['active_shards'] != wanted:
            raise RuntimeError('unexpected committed membership')
        if not add:
            latest = topology(self.client)
            if latest['generation'] != state['generation'] or latest['active_shards'] != wanted or migration_state(latest) != 'committed':
                raise RuntimeError('stop precondition failed')
            compose('stop', *GROUP)
        log(event='action_completed', action=action, generation=state['generation'], active_shards=wanted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='enable actual provisioning; default dry run')
    parser.add_argument('--confirm-capacity', action='store_true', help='operator checked Docker VM disk and capacity')
    for name, default in asdict(Config()).items():
        parser.add_argument('--' + name.replace('_', '-'), type=type(default), default=default)
    args = parser.parse_args()
    cfg = Config(**{name: getattr(args, name) for name in asdict(Config())})
    token = os.getenv('MIGRATION_TOKEN', '')
    if args.apply and (not token or not args.confirm_capacity):
        parser.error('--apply requires MIGRATION_TOKEN and --confirm-capacity')
    (ROOT / 'data').mkdir(exist_ok=True)
    with (ROOT / 'data' / 'autoscaler.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('another controller is running')
        with httpx.Client(timeout=8, trust_env=False) as client:
            cap = lambda: capacity_ok(args.confirm_capacity)
            executor = Executor(client, token, cfg, cap)
            policy = Policy(cfg, time.monotonic())
            log(event='controller_started', mode='apply' if args.apply else 'dry_run', policy=asdict(cfg))
            try:
                while True:
                    e = collect(client)
                    capacity = cap() if len(e.active) == 2 and e.p99_ms is not None and e.p99_ms > cfg.high else False
                    action, reason, seconds = policy.evaluate(e, time.monotonic(), capacity)
                    log(event='evaluation', action=action, reason=reason, sustained_seconds=seconds, capacity_ok=capacity, **e.facts())
                    if action != 'no_action':
                        if args.apply:
                            try:
                                executor.execute(action, e)
                            except (RuntimeError, ValueError, KeyError, OSError, httpx.HTTPError, subprocess.SubprocessError) as exc:
                                log(event='action_failed', action=action, error=type(exc).__name__, intervention_required=True)
                                return 1
                        policy.completed(time.monotonic())
                    time.sleep(cfg.interval)
            except KeyboardInterrupt:
                log(event='controller_stopped')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
