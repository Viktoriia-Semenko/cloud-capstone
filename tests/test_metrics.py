from urllib.request import urlopen
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from prometheus_client import generate_latest

from coordinator import main as coordinator
from observability import metrics as instrumentation
from shard import main as shard


def samples(metrics, metric, **labels):
    return sum(
        sample.value
        for family in metrics.registry.collect()
        for sample in family.samples
        if sample.name == metric and all(sample.labels.get(k) == v for k, v in labels.items())
    )


REQUESTS = "capstone_http_requests_total"
ERRORS = "capstone_http_server_errors_total"
COUNT = "capstone_http_request_duration_seconds_count"


def test_coordinator_records_success_client_error_and_unavailable(monkeypatch):
    name = "metrics-" + uuid4().hex
    client = TestClient(coordinator.app)
    monkeypatch.setattr(coordinator, "topology_ready", lambda: True)
    monkeypatch.setattr(coordinator, "shards", {})
    labels = dict(traffic="crud", route="/tables/{table}/records", method="POST")
    before = samples(coordinator.metrics, REQUESTS, **labels)
    errors = samples(coordinator.metrics, ERRORS, **labels)
    count = samples(coordinator.metrics, COUNT, **labels)
    try:
        assert client.post("/tables", json={"name": name, "partition_key": "id"}).status_code == 201
        url = f"/tables/{name}/records"
        assert client.post(url, json={"key": "private-key", "value": {}}).status_code == 201
        assert client.post(url, json={"key": "private-key", "value": {}}).status_code == 409
        monkeypatch.setattr(coordinator, "topology_ready", lambda: False)
        assert client.post(url, json={"key": "other", "value": {}}).status_code == 503
        assert samples(coordinator.metrics, REQUESTS, **labels) - before == 3
        assert samples(coordinator.metrics, ERRORS, **labels) - errors == 1
        assert samples(coordinator.metrics, COUNT, **labels) - count == 3
        assert name.encode() not in generate_latest(coordinator.metrics.registry)
        assert b"private-key" not in generate_latest(coordinator.metrics.registry)
    finally:
        coordinator.tables.pop(name, None)
        coordinator.records.pop(name, None)


def test_shard_state_and_replication_are_separate(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARD_DB_PATH", str(tmp_path / "replica.sqlite3"))
    client = TestClient(shard.app)
    data = dict(traffic="crud", route="/internal/tables/{table}/records/{key}/state")
    repl = dict(traffic="replication", route="/internal/replication/status")
    before_data = samples(shard.metrics, REQUESTS, **data)
    before_repl = samples(shard.metrics, REQUESTS, **repl)
    assert client.get("/internal/tables/t/records/k/state").status_code == 200
    assert client.get("/internal/replication/status").status_code == 200
    assert samples(shard.metrics, REQUESTS, **data) == before_data + 1
    assert samples(shard.metrics, REQUESTS, **repl) == before_repl + 1
    assert samples(shard.metrics, REQUESTS, **data, shard_id=shard.SHARD_ID, replica_id=shard.REPLICA_ID) >= 1


def test_health_unknown_paths_and_unhandled_errors():
    metrics = instrumentation.HttpMetrics("coordinator")
    app = FastAPI()
    app.add_middleware(instrumentation.MetricsMiddleware, metrics=metrics)

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/tables/{table}/records/{key}")
    def read(table: str, key: str):
        if key == "explode":
            raise RuntimeError("test failure")
        raise HTTPException(404)

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/health").status_code == 200
    assert client.get("/metrics").status_code == 404
    for i in range(10):
        assert client.get(f"/unknown-secret-{i}").status_code == 404
    assert samples(metrics, REQUESTS, traffic="crud") == 0
    assert client.get("/tables/t/records/missing").status_code == 404
    assert client.get("/tables/t/records/explode").status_code == 500
    assert samples(metrics, REQUESTS, traffic="crud", status_class="4xx") == 1
    assert samples(metrics, ERRORS, traffic="crud", status_class="5xx") == 1
    assert samples(metrics, COUNT, traffic="crud") == 2
    assert samples(metrics, REQUESTS, route="unmatched") == 11
    output = generate_latest(metrics.registry)
    assert b"unknown-secret" not in output and b"explode" not in output
    for boundary in (b'le="0.25"', b'le="0.5"', b'le="1.0"'):
        assert boundary in output


def test_private_http_listener(monkeypatch):
    metrics = instrumentation.HttpMetrics("coordinator")
    metrics.observe({"method": "GET"}, 404, 0.01)
    monkeypatch.setenv("METRICS_PORT", "0")
    original = instrumentation.start_http_server
    port = []

    def start(*args, **kwargs):
        server, thread = original(*args, **kwargs)
        port.append(server.server_port)
        return server, thread

    monkeypatch.setattr(instrumentation, "start_http_server", start)
    with metrics.serve():
        with urlopen(f"http://127.0.0.1:{port[0]}/metrics", timeout=2) as response:
            assert b"capstone_http_requests_total" in response.read()
    with pytest.raises(OSError):
        urlopen(f"http://127.0.0.1:{port[0]}/metrics", timeout=1)
