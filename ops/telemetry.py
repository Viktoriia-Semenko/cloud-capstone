from dataclasses import asdict, dataclass, field
import math
import time

import httpx

COORD = 'http://127.0.0.1:8080'
PROM = 'http://127.0.0.1:9090'
ALERT = 'http://127.0.0.1:9093'
BASE = 'job="capstone-coordinator",traffic="crud"'
ALERT_NAMES = {'NodeDown', 'HighLatency', 'ReplicationLag', 'ReplicationTelemetryMissing'}
BUSY = {'copying', 'prepared', 'finalizing'}


@dataclass
class Evidence:
    generation: int = 0
    active: list[str] = field(default_factory=list)
    migration: str = 'unknown'
    p99_ms: float | None = None
    samples: float = 0
    healthy: bool = False
    fresh: bool = False
    alerts: list[str] = field(default_factory=list)
    distribution: dict[str, int] = field(default_factory=dict)
    problem: str = 'unavailable'

    def facts(self):
        return asdict(self)


def get_json(client, url, **kwargs):
    response = client.get(url, **kwargs)
    response.raise_for_status()
    return response.json()


def query(client, expression):
    body = get_json(client, PROM + '/api/v1/query', params={'query': expression})
    if body['status'] != 'success' or body['data']['resultType'] != 'vector':
        raise ValueError('invalid Prometheus vector')
    return body['data']['result']


def scalar(client, expression):
    rows = query(client, expression)
    if len(rows) != 1:
        raise ValueError('missing or ambiguous metric')
    value = float(rows[0]['value'][1])
    if not math.isfinite(value):
        raise ValueError('non-finite metric')
    return value


def expected_nodes(active):
    return {'coordinator'} | {s + suffix for s in active for suffix in ('', '-follower-1', '-follower-2')}


def topology(client):
    state = get_json(client, COORD + '/shards/topology')
    if state['active_shards'] not in (['shard-1', 'shard-2'], ['shard-1', 'shard-2', 'shard-3']):
        raise ValueError('unknown topology')
    return state


def migration_state(state):
    job = state.get('migration')
    if not job:
        return 'idle'
    if job['status'] == 'aborted' and job['progress'].get('phase') in {'fencing', 'final_replay', 'verifying', 'verified'} and not job.get('fences_restored'):
        return 'recovery_required'
    return job['status']


def collect(client):
    e = Evidence()
    try:
        state = topology(client)
        e.generation, e.active, e.migration = state['generation'], state['active_shards'], migration_state(state)
        expected = expected_nodes(e.active)
        up = query(client, 'up{job=~"capstone-coordinator|capstone-shards"}')
        stamps = query(client, 'timestamp(up{job=~"capstone-coordinator|capstone-shards"})')
        now = time.time()
        e.fresh = (len(stamps) == len(expected) and {r['metric']['node'] for r in stamps} == expected
                   and all(-5 <= now - float(r['value'][1]) <= 20 for r in stamps)
                   and 0 <= scalar(client, f'time() - min(timestamp(capstone_http_request_duration_seconds_count{{{BASE}}}))') <= 20)
        e.samples = scalar(client, f'sum(increase(capstone_http_request_duration_seconds_count{{{BASE}}}[1m]))')
        if e.samples < 0:
            raise ValueError('negative sample count')
        if e.samples > 0:
            e.p99_ms = 1000 * scalar(client, f'histogram_quantile(0.99, sum by (le) (rate(capstone_http_request_duration_seconds_bucket{{{BASE}}}[1m])))')
        alerts = get_json(client, ALERT + '/api/v2/alerts')
        if not isinstance(alerts, list):
            raise ValueError('invalid alerts')
        e.alerts = sorted({a['labels']['alertname'] for a in alerts if a['labels']['alertname'] in ALERT_NAMES
                           and (a['labels']['alertname'] != 'HighLatency' or a['labels'].get('node') == 'coordinator')})
        ready = query(client, 'capstone_node_ready{job=~"capstone-coordinator|capstone-shards"}')
        followers = expected - {'coordinator'} - set(e.active)
        valid = query(client, 'capstone_replication_telemetry_valid{job="capstone-shards",role="follower"}')
        lag = query(client, 'capstone_replication_lag_seconds{job="capstone-shards",role="follower"}')
        def all_followers(rows, predicate):
            return (len(rows) == len(followers) and {r['metric']['node'] for r in rows} == followers
                    and all(predicate(float(r['value'][1])) for r in rows))
        e.healthy = (len(up) == len(expected) and {r['metric']['node'] for r in up} == expected
                     and all(float(r['value'][1]) == 1 for r in up)
                     and len(ready) == len(expected) and {r['metric']['node'] for r in ready} == expected
                     and all(float(r['value'][1]) == 1 for r in ready)
                     and all_followers(valid, lambda v: v == 1)
                     and all_followers(lag, lambda v: 0 <= v <= 5)
                     and not set(e.alerts) & (ALERT_NAMES - {'HighLatency'})
                     and get_json(client, COORD + '/ready').get('status') == 'ready')
        e.problem = '' if e.fresh and e.healthy else 'stale_or_unhealthy_telemetry'

        try:
            if (scalar(client, 'capstone_distribution_generation') == e.generation
                    and 0 <= scalar(client, 'capstone_distribution_sample_age_seconds') <= 90
                    and 0 <= scalar(client, 'time() - min(timestamp(capstone_shard_owned_live_records))') <= 20):
                rows = query(client, 'capstone_shard_owned_live_records')
                values = {r['metric']['logical_shard']: float(r['value'][1]) for r in rows}
                if set(values) == set(e.active) and all(math.isfinite(v) and v >= 0 and v.is_integer() for v in values.values()):
                    e.distribution = {k: int(v) for k, v in values.items()}
        except (ValueError, KeyError, TypeError, httpx.HTTPError):
            pass
        end = topology(client)
        if end['generation'] != e.generation or migration_state(end) != e.migration:
            e.fresh = False
            e.problem = 'topology_changed_during_sample'
    except (ValueError, KeyError, TypeError, IndexError, httpx.HTTPError) as exc:
        e.fresh = e.healthy = False
        e.problem = type(exc).__name__
    return e
