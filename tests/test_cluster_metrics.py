import asyncio
import json
import math
import sqlite3
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry

from observability.cluster import CoordinatorCollector, ShardCollector, registered_collector
from observability.metrics import HttpMetrics, MetricsMiddleware
from shard.replication import FollowerReplication
from shard.storage import SQLiteStore


def sample(collector, name):
    registry = CollectorRegistry()
    with registered_collector(registry, collector):
        return registry.get_sample_value(name)


def test_leader_counts_live_records_only(tmp_path):
    store = SQLiteStore(str(tmp_path / 'leader.db'))
    store.mutate('t', 'a', 'CREATE', {})
    store.mutate('t', 'b', 'CREATE', {})
    store.mutate('t', 'b', 'DELETE')
    assert sample(ShardCollector(store, 'leader'), 'capstone_shard_live_records') == 1
    assert sample(ShardCollector(store, 'follower'), 'capstone_shard_live_records') is None
    assert sample(ShardCollector(store, 'leader'), 'capstone_node_ready') == 1
    assert sample(CoordinatorCollector(lambda: False), 'capstone_node_ready') == 0


def test_lag_uses_oldest_pending_event_and_idle_is_zero(tmp_path, monkeypatch):
    store = SQLiteStore(str(tmp_path / 'leader.db'))
    monkeypatch.setattr('shard.storage.time.time', lambda: 100.0)
    store.mutate('t', 'a', 'CREATE', {})
    monkeypatch.setattr('shard.storage.time.time', lambda: 103.0)
    store.mutate('t', 'b', 'CREATE', {})
    monkeypatch.setattr('shard.storage.time.time', lambda: 110.0)
    assert store.read_events(0, 1, telemetry=True)['lag'] == {'events': 1, 'seconds': 7.0}
    assert store.read_events(2, telemetry=True)['lag'] == {'events': 0, 'seconds': 0.0}
    assert store.read_events(3, telemetry=True)['lag'] is None


def test_old_db_migration_preserves_log_and_unknown_age(tmp_path):
    path = str(tmp_path / 'old.db')
    store = SQLiteStore(path)
    store.mutate('t', 'a', 'CREATE', {})
    store.mutate('t', 'b', 'CREATE', {})
    before = store.read_events()
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE events DROP COLUMN created_at')
    reopened = SQLiteStore(path)
    assert reopened.read_events() == before
    assert reopened.read_events(0, 1, telemetry=True)['lag'] == {'events': 1, 'seconds': None}
    assert reopened.mutate('t', 'a', 'UPDATE', {})['sequence'] == 3


def test_follower_lag_freshness_failure_and_recovery(tmp_path, monkeypatch):
    leader = SQLiteStore(str(tmp_path / 'leader.db'))
    follower = SQLiteStore(str(tmp_path / 'follower.db'))
    for key in ('a', 'b'):
        leader.mutate('t', key, 'CREATE', {})
    worker = FollowerReplication(follower, 'http://leader', batch_size=1)
    collector = ShardCollector(follower, 'follower', worker)
    assert math.isnan(sample(collector, 'capstone_replication_lag_seconds'))
    failing = False
    def handler(request):
        if failing:
            return httpx.Response(503)
        assert request.url.params['telemetry'] == 'true'
        return httpx.Response(200, json=leader.read_events(int(request.url.params['after']), 1, telemetry=True))
    async def run():
        nonlocal failing
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await worker.sync_once(client)
            assert sample(collector, 'capstone_replication_lag_events') == 1
            assert sample(collector, 'capstone_replication_telemetry_valid') == 1
            # Stale samples must not masquerade as zero lag.
            t, count, age = worker._lag_sample
            worker._lag_sample = (t - 6, count, age)
            assert math.isnan(sample(collector, 'capstone_replication_lag_events'))
            await worker.sync_once(client)
            assert sample(collector, 'capstone_replication_lag_seconds') == 0
            failing = True
            try:
                await worker.sync_once(client)
            except httpx.HTTPStatusError:
                pass
            else:
                raise AssertionError('expected poll failure')
            assert sample(collector, 'capstone_replication_telemetry_valid') == 0
            assert math.isnan(sample(collector, 'capstone_replication_lag_seconds'))
            failing = False
            await worker.sync_once(client)
            assert sample(collector, 'capstone_replication_telemetry_valid') == 1
            assert sample(collector, 'capstone_replication_lag_events') == 0
    asyncio.run(run())


def test_eligible_sli_excludes_validation_errors_and_monitoring():
    metrics = HttpMetrics('coordinator')
    app = FastAPI()
    app.add_middleware(MetricsMiddleware, metrics=metrics)
    @app.get('/tables/{table}/records/{key}')
    def read(table: str, key: str):
        code = int(key)
        if code != 200:
            raise HTTPException(code)
        return {}
    @app.get('/health')
    def health():
        return {}
    client = TestClient(app)
    for code in (200, 404, 409, 422, 503):
        assert client.get(f'/tables/t/records/{code}').status_code == code
    client.get('/health')
    labels = {'service': 'coordinator', 'outcome': 'non_server_error'}
    name = 'capstone_sli_request_duration_seconds_count'
    assert metrics.registry.get_sample_value(name, labels) == 3
    assert metrics.registry.get_sample_value(name, {**labels, 'outcome': 'server_error'}) == 1


def test_dashboard_contains_required_queries_and_unique_ids():
    path = Path(__file__).resolve().parents[1] / 'monitoring/grafana/dashboards/capstone-m4.json'
    data = json.loads(path.read_text())
    panels = data['panels']
    assert len({p['id'] for p in panels}) == len(panels)
    expressions = '\n'.join(t['expr'] for p in panels for t in p['targets'])
    for term in ('histogram_quantile(0.5,', 'histogram_quantile(0.95,', 'histogram_quantile(0.99,',
                 'capstone_replication_lag_events', 'capstone_replication_lag_seconds',
                 'capstone_shard_live_records{role="leader"}', 'capstone_node_ready', 'le="0.5"', '[24h]'):
        assert term in expressions
    assert all(t['datasource']['uid'] == 'capstone-prometheus' for p in panels for t in p['targets'])


def test_owned_distribution_sample_and_missing_values():
    registry = CollectorRegistry()
    collector = CoordinatorCollector(lambda: True, lambda: ({'shard-1': 2, 'shard-3': 0}, 4, 3.5))
    with registered_collector(registry, collector):
        assert registry.get_sample_value('capstone_shard_owned_live_records', {'logical_shard': 'shard-1'}) == 2
        assert registry.get_sample_value('capstone_shard_owned_live_records', {'logical_shard': 'shard-3'}) == 0
        assert registry.get_sample_value('capstone_shard_owned_live_records', {'logical_shard': 'shard-2'}) is None
        assert registry.get_sample_value('capstone_distribution_generation') == 4
        assert registry.get_sample_value('capstone_distribution_sample_age_seconds') == 3.5
    with registered_collector(registry, CoordinatorCollector(lambda: True, lambda: None)):
        assert registry.get_sample_value('capstone_distribution_generation') is None
