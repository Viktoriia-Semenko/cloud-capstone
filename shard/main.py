import asyncio
import hmac
import os
import sqlite3
from contextlib import asynccontextmanager, suppress
from functools import lru_cache
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

from coordinator.quorum import ReplicaState
from observability.metrics import HttpMetrics, MetricsMiddleware
from observability.cluster import ShardCollector, registered_collector
from observability.tracing import TraceMiddleware, traced_client, log_event
from observability.build_info import build_identity
from shard.replication import FollowerReplication
from shard.storage import RecordExists, RecordMissing, SQLiteStore, StaleGeneration
from shard.write_quorum import wait_for_write_quorum, write_settings


SHARD_ID = os.getenv("SHARD_ID", "shard-1")
REPLICA_ID = os.getenv("REPLICA_ID", f"{SHARD_ID}-leader")
REPLICA_ROLE = os.getenv("REPLICA_ROLE", "leader")

metrics = HttpMetrics("shard", SHARD_ID, REPLICA_ID)

if REPLICA_ROLE not in {"leader", "follower"}:
    raise ValueError("REPLICA_ROLE must be leader or follower")


@lru_cache(maxsize=1)
def store_for_path(path: str) -> SQLiteStore:
    return SQLiteStore(path, origin=SHARD_ID)


def get_store() -> SQLiteStore:
    return store_for_path(os.getenv("SHARD_DB_PATH", f"data/{REPLICA_ID}.sqlite3"))


def require_leader():
    if REPLICA_ROLE != "leader":
        raise HTTPException(
            status_code=403,
            detail="Followers do not accept client writes",
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_store()

    if REPLICA_ROLE == "leader":
        write_settings()

    coordinator_url = os.getenv(
        "COORDINATOR_URL",
        "http://127.0.0.1:8000",
    ).rstrip("/")

    shard_url = os.environ["SHARD_URL"].rstrip("/")

    async with traced_client(timeout=5.0) as client:
        response = await client.post(
            f"{coordinator_url}/shards/register",
            json={
                "shard_id": SHARD_ID,
                "replica_id": REPLICA_ID,
                "role": REPLICA_ROLE,
                "url": shard_url,
            },
        )

        response.raise_for_status()

    log_event("shard_registered", "shard", shard_id=SHARD_ID, replica_id=REPLICA_ID, role=REPLICA_ROLE)

    replication = None
    worker = None

    if REPLICA_ROLE == "follower":
        replication = FollowerReplication(
            get_store(),
            os.environ["LEADER_URL"],
            poll_interval=float(os.getenv("REPLICATION_POLL_INTERVAL", "0.25")),
            shard_id=SHARD_ID, replica_id=REPLICA_ID,
        )
        worker = asyncio.create_task(replication.run())

    app.state.replication = replication

    try:
        with registered_collector(metrics.registry, ShardCollector(get_store(), REPLICA_ROLE, replication)):
            with metrics.serve():
                yield
    finally:
        if worker is not None:
            worker.cancel()

            with suppress(asyncio.CancelledError):
                await worker


app = FastAPI(
    title="Cloud Capstone Shard",
    description="Storage shard for the distributed key-value store",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(TraceMiddleware, service="shard", shard_id=SHARD_ID, replica_id=REPLICA_ID)
app.add_middleware(MetricsMiddleware, metrics=metrics)


class RecordCreate(BaseModel):
    key: str = Field(min_length=1)
    value: dict[str, Any]

    @field_validator("key")
    @classmethod
    def validate_key(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Key must not be blank")

        return value


class ValueUpdate(BaseModel):
    value: dict[str, Any]


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "shard",
        "shard_id": SHARD_ID,
        "replica_id": REPLICA_ID,
        "role": REPLICA_ROLE,
    }


@app.get("/ready")
def ready():
    try:
        get_store().check_storage()
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Local storage unavailable") from None
    return {"status": "ready"}


@app.get("/version")
def version():
    return {"service": "shard", "shard_id": SHARD_ID, "replica_id": REPLICA_ID,
            "role": REPLICA_ROLE, **build_identity()}


def client_write_generation(x_ring_generation: int | None = Header(default=None),
                            x_migration_token: str | None = Header(default=None)):
    token = os.getenv("MIGRATION_TOKEN", "")
    if token and (not x_migration_token or not hmac.compare_digest(token.encode(), x_migration_token.encode())):
        raise HTTPException(status_code=403, detail="Write access denied")
    if token and x_ring_generation is None:
        raise HTTPException(status_code=409, detail="Ring generation required")
    return x_ring_generation if x_ring_generation is not None else 1


async def write_mutation(table: str, key: str, operation: str, value=None, generation=1):
    try:
        writes, urls, timeout = write_settings()
        event = await asyncio.to_thread(
            get_store().mutate, table, key, operation, value, generation
        )
    except StaleGeneration:
        raise HTTPException(status_code=503, detail="Write fenced by topology generation") from None
    except RecordExists:
        raise HTTPException(status_code=409, detail="Record already exists") from None
    except RecordMissing:
        raise HTTPException(status_code=404, detail="Record not found") from None

    if not await wait_for_write_quorum(
        event["sequence"], REPLICA_ID, writes, urls, timeout
    ):
        raise HTTPException(
            status_code=503,
            detail="Write quorum unavailable; mutation may already be stored",
        )

    return event


@app.post(
    "/internal/tables/{table}/records",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_leader)],
)
async def create_record(table: str, record: RecordCreate, generation: int = Depends(client_write_generation)):
    event = await write_mutation(table, record.key, "CREATE", record.value, generation)

    return {"key": event["key"], "value": event["value"]}


@app.get("/internal/tables/{table}/records/{key}")
def read_record(table: str, key: str):
    state = get_store().read_state(table, key)

    if state["deleted"]:
        raise HTTPException(status_code=404, detail="Record not found")

    return {"key": key, "value": state["value"]}


@app.get("/internal/tables/{table}/records/{key}/exists")
def record_exists(table: str, key: str):
    return {"exists": not get_store().read_state(table, key)["deleted"]}


@app.get("/internal/tables/{table}/records/{key}/state")
def record_state(table: str, key: str):
    return get_store().read_state(table, key)


@app.put("/internal/tables/{table}/records/{key}/repair")
def repair_record(table: str, key: str, state: ReplicaState):
    if REPLICA_ROLE != "follower":
        raise HTTPException(status_code=403, detail="Only followers accept read repair")

    if key != state.key or state.version < 1:
        raise HTTPException(status_code=422, detail="Invalid repair state")

    try:
        repaired = get_store().repair_state(table, key, state.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None

    return {"repaired": repaired}


@app.put("/internal/tables/{table}/records/{key}", dependencies=[Depends(require_leader)])
async def update_record(table: str, key: str, update: ValueUpdate, generation: int = Depends(client_write_generation)):
    event = await write_mutation(table, key, "UPDATE", update.value, generation)

    return {"key": key, "value": event["value"]}


@app.delete(
    "/internal/tables/{table}/records/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_leader)],
)
async def delete_record(table: str, key: str, generation: int = Depends(client_write_generation)):
    await write_mutation(table, key, "DELETE", generation=generation)


@app.get("/internal/replication/log", dependencies=[Depends(require_leader)])
def replication_log(
    after: int = Query(0, ge=0, le=2**63 - 1),
    limit: int = Query(100, ge=1, le=1000),
    telemetry: bool = False,
):
    return get_store().read_events(after, limit, telemetry=telemetry)


@app.get("/internal/replication/status")
def replication_status():
    replication = getattr(app.state, "replication", None)

    if REPLICA_ROLE == "leader":
        offset = get_store().latest_sequence()

        return {
            "replica_id": REPLICA_ID,
            "role": REPLICA_ROLE,
            "last_offset": offset,
        }

    return {
        "replica_id": REPLICA_ID,
        "role": REPLICA_ROLE,
        "last_offset": get_store().replication_offset(),
        "startup_offset": replication.startup_offset if replication else None,
        "last_error": replication.last_error if replication else None,
    }


def require_migration_access(x_migration_token: str | None = Header(default=None)):
    require_leader()
    token = os.getenv("MIGRATION_TOKEN", "")
    if not token or not x_migration_token or not hmac.compare_digest(token.encode(), x_migration_token.encode()):
        raise HTTPException(status_code=403, detail="Migration access denied")


class MigrationImport(BaseModel):
    table: str = Field(min_length=1)
    state: ReplicaState


@app.get("/internal/migration/scan", dependencies=[Depends(require_migration_access)])
def migration_scan(after_table: str | None = None, after_key: str | None = None,
                   limit: int = Query(100, ge=1, le=1000)):
    if (after_table is None) != (after_key is None):
        raise HTTPException(status_code=422, detail="Both cursor fields are required")
    after = (after_table, after_key) if after_table is not None else None
    return get_store().scan_states(after, limit)


@app.post("/internal/migration/import", dependencies=[Depends(require_migration_access)])
async def migration_import(request: MigrationImport):
    try:
        _, urls, timeout = write_settings()
        if len(set(url.rstrip("/") for url in urls)) != 2:
            raise HTTPException(status_code=503, detail="Migration requires two configured followers")
        result = await asyncio.to_thread(get_store().import_state, request.table, request.state.model_dump())
    except ValueError:
        raise HTTPException(status_code=409, detail="Invalid or conflicting migration state") from None
    if not await wait_for_write_quorum(result["sequence"], REPLICA_ID, 3, urls, timeout):
        raise HTTPException(status_code=503, detail="Migration durability unconfirmed; retry safely")
    return result


class FenceRequest(BaseModel):
    source_generation: int = Field(ge=1)
    job_id: str = Field(min_length=1, max_length=128)
    rollback: bool = False


@app.post("/internal/migration/fence", dependencies=[Depends(require_migration_access)])
def migration_fence(request: FenceRequest):
    try:
        generation = get_store().fence_generation(request.source_generation, request.job_id, rollback=request.rollback)
    except StaleGeneration:
        raise HTTPException(status_code=409, detail="Conflicting write fence") from None
    return {"generation": generation}
