import asyncio
import json
import logging
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from coordinator import main as coordinator
from observability import tracing
from shard import main as shard


@pytest.fixture
def entries(caplog):
    tracing.logger.addHandler(caplog.handler)
    try:
        yield lambda: [json.loads(r.message) for r in caplog.records if r.name == tracing.logger.name]
    finally:
        tracing.logger.removeHandler(caplog.handler)


def test_correlates_real_coordinator_and_shard_requests(monkeypatch, tmp_path, entries):
    name = "private-table-" + uuid4().hex
    key = "private-key"
    secret = "private-value"
    trace = uuid4().hex
    monkeypatch.setenv("SHARD_DB_PATH", str(tmp_path / "shard.sqlite3"))
    monkeypatch.setenv("WRITE_QUORUM", "1")
    monkeypatch.delenv("EXPECTED_SHARDS", raising=False)
    monkeypatch.setattr(coordinator, "topology_ready", lambda: True)
    monkeypatch.setattr(coordinator, "shards", {"shard-1": "http://shard"})
    monkeypatch.setattr(coordinator.hash_ring, "get_shard", lambda *args: "shard-1")
    monkeypatch.setattr(shard, "REPLICA_ROLE", "leader")
    original_client = httpx.AsyncClient
    def routed_client(**kwargs):
        return original_client(transport=httpx.ASGITransport(app=shard.app), **kwargs)
    monkeypatch.setattr(tracing.httpx, "AsyncClient", routed_client)
    client = TestClient(coordinator.app)
    try:
        assert client.post("/tables", json={"name": name, "partition_key": "id"}).status_code == 201
        result = client.post(f"/tables/{name}/records", json={"key": key, "value": {"secret": secret}}, headers={"X-Trace-ID": trace})
        assert result.status_code == 201
        assert result.headers["X-Trace-ID"] == trace
        matching = [e for e in entries() if e["trace_id"] == trace]
        assert {e["service"] for e in matching} == {"coordinator", "shard"}
        assert all(e["status"] == 201 and e["duration_ms"] >= 0 for e in matching)
        assert all(e["route"].endswith("/tables/{table}/records") for e in matching)
        assert not any(value in json.dumps(entries()) for value in (name, key, secret))
    finally:
        coordinator.tables.pop(name, None)
        coordinator.records.pop(name, None)


def test_invalid_missing_and_duplicate_trace_ids(entries):
    client = TestClient(coordinator.app)
    ids = []
    for headers in ({}, {"X-Trace-ID": "private-credential"}, {"X-Trace-ID": "a" * 1000}, {"X-Trace-ID": "0" * 32}, [("X-Trace-ID", "a" * 32), ("X-Trace-ID", "b" * 32)]):
        result = client.get("/health", headers=headers)
        trace = result.headers["X-Trace-ID"]
        assert tracing.TRACE_PATTERN.fullmatch(trace.encode())
        assert trace not in {"0" * 32, "a" * 32, "b" * 32}
        ids.append(trace)
    assert len(set(ids)) == 5
    assert not any("private-credential" in json.dumps(e) for e in entries())


def test_http_errors_and_unhandled_failure_are_safe(entries):
    app = FastAPI()
    app.add_middleware(tracing.TraceMiddleware, service="test")
    @app.get("/items/{key}")
    def fail(key):
        if key == "private-key":
            raise RuntimeError("private-value")
        raise HTTPException(404, "not found")
    client = TestClient(app)
    for path, code in [("/items/private-key", 500), ("/items/absent", 404), ("/unknown-secret", 404)]:
        result = client.get(path)
        assert result.status_code == code
        assert entries()[-1]["status"] == code
        assert entries()[-1]["trace_id"] == result.headers["X-Trace-ID"]
    assert entries()[-1]["route"] == "unmatched"
    assert any(e.get("error_type") == "RuntimeError" and e["level"] == "ERROR" for e in entries())
    assert not any(value in json.dumps(entries()) for value in ("private-key", "private-value", "unknown-secret"))


def test_concurrent_outbound_calls_keep_separate_contexts():
    seen = []
    def handler(request):
        seen.append(request.headers["X-Trace-ID"])
        return httpx.Response(200)
    async def run():
        async with tracing.traced_client(transport=httpx.MockTransport(handler)) as client:
            async def call(trace):
                with tracing.trace_scope(trace):
                    await asyncio.sleep(0)
                    await client.get("http://shard/internal/replication/log")
                    await client.get("http://shard/internal/replication/status")
            a, b = uuid4().hex, uuid4().hex
            await asyncio.gather(call(a), call(b))
            assert seen.count(a) == seen.count(b) == 2
            assert tracing.trace_id_var.get() is None
            await client.get("http://shard/internal/replication/log")
            assert seen[-1] not in {a, b}
    asyncio.run(run())


def test_background_replication_correlates_applied_batch(tmp_path, monkeypatch, entries):
    from shard.replication import FollowerReplication
    from shard.storage import SQLiteStore

    leader = SQLiteStore(str(tmp_path / "leader.sqlite3"))
    follower = SQLiteStore(str(tmp_path / "follower.sqlite3"))
    leader.mutate("t", "private-key", "CREATE", {"secret": "private-value"})
    seen = []
    def handler(request):
        seen.append(request.headers["X-Trace-ID"])
        return httpx.Response(200, json=leader.read_events(int(request.url.params["after"])))
    original_client = httpx.AsyncClient
    monkeypatch.setattr(tracing.httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    worker = FollowerReplication(follower, "http://leader", poll_interval=0.01, shard_id="shard-1", replica_id="f1")
    async def run():
        task = asyncio.create_task(worker.run())
        try:
            for _ in range(100):
                if any(e["event"] == "replication_applied" for e in entries()) and len(seen) >= 2:
                    break
                await asyncio.sleep(0.01)
            applied = next(e for e in entries() if e["event"] == "replication_applied")
            assert applied["trace_id"] == seen[0]
            assert applied["replica_id"] == "f1"
            assert seen[0] != seen[1]
            assert "private-key" not in json.dumps(applied)
            assert follower.replication_offset() == 1
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    asyncio.run(run())
