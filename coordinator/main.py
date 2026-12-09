import asyncio
import hmac
import uuid
import os
from contextlib import asynccontextmanager, suppress
import httpx
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, status, Response
from pydantic import AnyHttpUrl, BaseModel, Field, field_validator
from coordinator.hash_ring import ConsistentHashRing
from coordinator.topology import TopologyStore
from coordinator.migration import MigrationCopy
from coordinator.quorum import QuorumConfig, read_quorum
from observability.metrics import HttpMetrics, MetricsMiddleware
from observability.cluster import CoordinatorCollector, registered_collector
from observability.tracing import TraceMiddleware, traced_client
from observability.build_info import build_identity


QUORUM = QuorumConfig.from_env()

metrics = HttpMetrics("coordinator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialise_topology()
    app.state.migration_task = None
    try:
        with registered_collector(metrics.registry, CoordinatorCollector(topology_ready)):
            with metrics.serve():
                yield
    finally:
        task = app.state.migration_task
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if topology_store is not None:
            clear_runtime_topology()


app = FastAPI(
    title="Cloud Capstone Coordinator",
    description="Coordinator for the sharded key-value store",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(TraceMiddleware, service="coordinator")
app.add_middleware(MetricsMiddleware, metrics=metrics)

tables = {}
records = {}
shards: dict[str, str] = {}
replica_sets: dict[str, dict[str, dict[str, str]]] = {}
hash_ring = ConsistentHashRing(virtual_nodes=100)
read_positions: dict[str, int] = {}
topology_store: TopologyStore | None = None
active_membership: set[str] = set()
ring_generation = 1


def clear_runtime_topology():
    global topology_store, ring_generation
    topology_store = None
    active_membership.clear()
    for mapping in (tables, records, shards, replica_sets, read_positions):
        mapping.clear()
    hash_ring.clear()
    ring_generation = 1


def initialise_topology():
    global topology_store, ring_generation
    path = os.getenv("COORDINATOR_DB_PATH")
    if not path:
        return
    clear_runtime_topology()
    store = TopologyStore(path, expected_shards(), expected_shards() | staged_shards())
    store.recover_interrupted()
    state, catalogue, members = store.load()
    active_membership.update(state["active_shards"])
    ring_generation = state["generation"]
    tables.update(catalogue)
    records.update({name: {} for name in catalogue})
    for member in members:
        replica_sets.setdefault(member["shard_id"], {})[member["replica_id"]] = member
        if member["role"] == "leader" and member["shard_id"] in active_membership:
            shards[member["shard_id"]] = member["url"]
    for shard_id in sorted(active_membership):
        hash_ring.add_shard(shard_id)
    topology_store = store


class TableDefinition(BaseModel):
    name: str = Field(min_length=1)
    partition_key: str = Field(min_length=1)

    @field_validator("name", "partition_key")
    @classmethod
    def validate_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Field must not be blank")
        return value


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


class ShardRegistration(BaseModel):
    shard_id: str = Field(min_length=1)
    url: AnyHttpUrl
    replica_id: str | None = Field(default=None, min_length=1)
    role: Literal["leader", "follower"] = "leader"

    @field_validator("shard_id", "replica_id")
    @classmethod
    def validate_shard_id(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Shard ID must not be blank")
        return value


def expected_shards() -> set[str]:
    return {item.strip() for item in os.getenv("EXPECTED_SHARDS", "").split(",") if item.strip()}


def staged_shards() -> set[str]:
    # Explicit opt-in: never admit arbitrary new groups into a fixed topology.
    return ({item.strip() for item in os.getenv("STAGED_SHARDS", "").split(",") if item.strip()}
            - expected_shards()) if expected_shards() else set()


def staged_member_url(shard_id: str, replica_id: str, role: str) -> str | None:
    # The staged Compose group has fixed DNS identities, not caller-selected URLs.
    if role == "leader" and replica_id == f"{shard_id}-leader":
        return f"http://{shard_id}:8003"
    if role == "follower" and replica_id in {f"{shard_id}-follower-1", f"{shard_id}-follower-2"}:
        return f"http://{replica_id}:8003"
    return None


def topology_ready() -> bool:
    expected = active_membership if topology_store is not None else expected_shards()
    return not expected or all(
        shard_id in shards
        and len(replica_sets.get(shard_id, {})) >= 3
        for shard_id in expected
    )


def require_topology() -> None:
    if not topology_ready():
        raise HTTPException(status_code=503, detail="Replica sets are not fully registered")


@app.get("/ready")
async def ready():
    require_topology()
    return {"status": "ready"}


@app.get("/replica-sets")
async def list_replica_sets():
    return {
        "logical_shards": len(replica_sets),
        "ring_generation": ring_generation,
        "active_shards": sorted(
            shard_id for shard_id in shards
            if topology_ready() and len(replica_sets.get(shard_id, {})) == 3
        ),
        "pending_shards": sorted(set(replica_sets) - active_membership if topology_store is not None else (set(replica_sets) & staged_shards()) - set(shards)),
        "registered_replicas": sum(len(group) for group in replica_sets.values()),
        "hash_positions": hash_ring.position_count,
        "replica_sets": {key: list(group.values()) for key, group in sorted(replica_sets.items())},
    }


@app.get("/shards/candidate/{shard_id}")
async def candidate_ring(shard_id: str):
    """Preview membership only; never mutate the active routing ring."""
    if shard_id not in staged_shards() or shard_id in active_membership:
        raise HTTPException(status_code=404, detail="Unknown staged shard")
    require_topology()
    group = list(replica_sets.get(shard_id, {}).values())
    complete = len(group) == 3 and sum(m["role"] == "leader" for m in group) == 1

    async def ready_member(client, member):
        try:
            health, ready = await asyncio.gather(
                client.get(member["url"] + "/health"),
                client.get(member["url"] + "/ready"),
            )
            identity = health.json()
            return (health.status_code == ready.status_code == 200
                    and identity.get("status") == "ok"
                    and all(identity.get(k) == member[k] for k in ("shard_id", "replica_id", "role"))
                    and ready.json().get("status") == "ready")
        except (httpx.RequestError, ValueError, AttributeError):
            return False

    eligible = False
    if complete:
        async with traced_client(timeout=2.0, trust_env=False) as client:
            eligible = all(await asyncio.gather(*(ready_member(client, m) for m in group)))
    candidate = ConsistentHashRing(virtual_nodes=hash_ring.virtual_nodes)
    for member_id in sorted(shards):
        candidate.add_shard(member_id)
    if eligible:
        candidate.add_shard(shard_id)
    return {
        "shard_id": shard_id,
        "status": "eligible" if eligible else "pending",
        "registered_replicas": len(group),
        "active_shards": sorted(shards),
        "active_hash_positions": hash_ring.position_count,
        "candidate_shards": sorted([*shards, shard_id] if eligible else shards),
        "candidate_hash_positions": candidate.position_count,
    }


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "coordinator",
    }


@app.get("/version")
def version():
    return {"service": "coordinator", **build_identity()}


@app.get("/shards/topology")
async def topology_status():
    if topology_store is not None:
        return topology_store.snapshot()
    return {"generation": ring_generation, "active_shards": sorted(shards), "migration": None}


class MigrationRequest(BaseModel):
    shard_id: str = Field(min_length=1)


async def run_seed_copy(store, job, leaders, token):
    try:
        async with traced_client(timeout=15.0, trust_env=False,
                                 headers={"X-Migration-Token": token}) as client:
            async with asyncio.timeout(900):
                await MigrationCopy(store, job, leaders, client).run()
    except asyncio.CancelledError:
        store.abort_migration(job["id"], "coordinator_shutdown")
        raise
    except Exception as exc:
        # Persist only the error type: do not disclose credentials or record contents.
        store.abort_migration(job["id"], type(exc).__name__)


@app.post("/shards/migrations", status_code=status.HTTP_202_ACCEPTED)
async def start_migration(request: MigrationRequest, x_migration_token: str | None = Header(default=None)):
    token = os.getenv("MIGRATION_TOKEN", "")
    if not token or not x_migration_token or not hmac.compare_digest(token.encode(), x_migration_token.encode()):
        raise HTTPException(status_code=403, detail="Migration access denied")
    store = topology_store
    if store is None:
        raise HTTPException(status_code=503, detail="Migration requires persistent topology")
    previous = getattr(app.state, "migration_task", None)
    if previous is not None and not previous.done():
        raise HTTPException(status_code=409, detail="Migration already running")
    candidate = await candidate_ring(request.shard_id)
    if candidate["status"] != "eligible":
        raise HTTPException(status_code=409, detail="Candidate is not ready")
    members = candidate["candidate_shards"]
    leaders = {}
    for shard_id in members:
        group = replica_sets.get(shard_id, {})
        leader = next((m for m in group.values() if m["role"] == "leader"), None)
        if leader is None:
            raise HTTPException(status_code=503, detail="Missing source or destination leader")
        # Migration credentials must never be forwarded to caller-selected hosts.
        ports = {"shard-1": 8001, "shard-2": 8002, "shard-3": 8003}
        if shard_id not in ports or leader["url"] != f"http://{shard_id}:{ports[shard_id]}":
            raise HTTPException(status_code=409, detail="Untrusted migration leader URL")
        leaders[shard_id] = leader["url"]
    try:
        job = store.begin_migration(uuid.uuid4().hex, members)
    except ValueError:
        raise HTTPException(status_code=409, detail="Migration already running or invalid candidate") from None
    app.state.migration_task = asyncio.create_task(run_seed_copy(store, job, leaders, token))
    return job


@app.post("/tables", status_code=status.HTTP_201_CREATED)
async def register_table(table: TableDefinition):
    if table.name in tables:
        raise HTTPException(
            status_code=409,
            detail="Table already exists",
        )

    if topology_store is not None and not topology_store.add_table(table.name, table.partition_key):
        raise HTTPException(status_code=409, detail="Table already exists")
    tables[table.name] = table.model_dump()
    records[table.name] = {}

    return tables[table.name]


@app.post(
    "/tables/{table}/records",
    status_code=status.HTTP_201_CREATED,
)
async def create_record(table: str, record: RecordCreate):
    require_topology()
    if table not in tables:
        raise HTTPException(
            status_code=404,
            detail="Table not found",
        )

    if shards:
        shard_id = hash_ring.get_shard(table, record.key)
        shard_url = shards[shard_id]

        try:
            async with traced_client(timeout=5.0) as client:
                shard_response = await client.post(
                    f"{shard_url}/internal/tables/{table}/records",
                    json=record.model_dump(),
                )
        except httpx.RequestError:
            raise HTTPException(
                status_code=503,
                detail="Shard unavailable",
            ) from None

        if shard_response.status_code == 503:
            raise HTTPException(
                status_code=503,
                detail=shard_response.json()["detail"],
            )

        if shard_response.status_code == 409:
            raise HTTPException(
                status_code=409,
                detail="Record already exists",
            )

        if shard_response.status_code != 201:
            raise HTTPException(
                status_code=502,
                detail="Unexpected response from shard",
            )

        return shard_response.json()

    if record.key in records[table]:
        raise HTTPException(
            status_code=409,
            detail="Record already exists",
        )

    records[table][record.key] = record.value

    return {
        "key": record.key,
        "value": record.value,
    }


def rotated_members(shard_id: str):
    members = sorted(
        replica_sets.get(shard_id, {}).values(),
        key=lambda replica: replica["replica_id"],
    )

    if not members:
        raise HTTPException(status_code=503, detail="No registered replicas")

    position = read_positions.get(shard_id, 0)
    start = position % len(members)
    next_position = position + 1
    read_positions[shard_id] = next_position
    candidates = members[start:] + members[:start]

    return candidates, next_position


async def balanced_read(shard_id: str, path: str):
    candidates, next_position = rotated_members(shard_id)

    async with traced_client(timeout=2.0) as client:
        for skipped, replica in enumerate(candidates):
            try:
                result = await client.get(replica["url"] + path)
            except httpx.RequestError:
                continue

            if result.status_code in {200, 404}:
                if read_positions.get(shard_id) == next_position:
                    read_positions[shard_id] = next_position + skipped

                return result, replica["replica_id"]

    raise HTTPException(status_code=503, detail="No available replicas")


@app.get("/quorum")
async def quorum_configuration():
    return {"N": 3, "W": QUORUM.writes, "R": QUORUM.reads}


def use_quorum(shard_id, consistency):
    return consistency == "quorum" and (
        bool(expected_shards()) or len(replica_sets.get(shard_id, {})) == 3
    )


async def quorum_state(shard_id, table, key):
    members, _ = rotated_members(shard_id)
    path = f"/internal/tables/{table}/records/{key}"

    return await read_quorum(members, path, key, QUORUM.reads)


@app.get("/tables/{table}/records/{key}")
async def read_record(
    table: str,
    key: str,
    response: Response,
    consistency: Literal["quorum", "leader", "eventual"] = "quorum",
):
    require_topology()
    if table not in tables:
        raise HTTPException(
            status_code=404,
            detail="Table not found",
        )

    if shards:
        shard_id = hash_ring.get_shard(table, key)

        if use_quorum(shard_id, consistency):
            state, headers = await quorum_state(shard_id, table, key)

            if state.deleted:
                raise HTTPException(
                    status_code=404,
                    detail="Record not found",
                    headers=headers,
                )

            response.headers.update(headers)

            return {"key": key, "value": state.value}

        if consistency == "eventual":
            result, replica_id = await balanced_read(
                shard_id,
                f"/internal/tables/{table}/records/{key}",
            )

            headers = {"X-Replica-Id": replica_id}

            if result.status_code == 404:
                raise HTTPException(
                    status_code=404,
                    detail="Record not found",
                    headers=headers,
                )

            response.headers.update(headers)

            return result.json()

        shard_url = shards[shard_id]

        try:
            async with traced_client(timeout=5.0) as client:
                shard_response = await client.get(
                    f"{shard_url}/internal/tables/{table}/records/{key}"
                )
        except httpx.RequestError:
            raise HTTPException(
                status_code=503,
                detail="Shard unavailable",
            ) from None

        if shard_response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Record not found",
            )

        if shard_response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail="Unexpected response from shard",
            )

        return shard_response.json()

    if key not in records[table]:
        raise HTTPException(
            status_code=404,
            detail="Record not found",
        )

    return {
        "key": key,
        "value": records[table][key],
    }


@app.get("/tables/{table}/records/{key}/exists")
async def record_exists(
    table: str,
    key: str,
    response: Response,
    consistency: Literal["quorum", "leader", "eventual"] = "quorum",
):
    require_topology()
    if table not in tables:
        raise HTTPException(
            status_code=404,
            detail="Table not found",
        )

    if shards:
        shard_id = hash_ring.get_shard(table, key)

        if use_quorum(shard_id, consistency):
            state, headers = await quorum_state(shard_id, table, key)
            response.headers.update(headers)

            return {"exists": not state.deleted}

        if consistency == "eventual":
            result, replica_id = await balanced_read(
                shard_id,
                f"/internal/tables/{table}/records/{key}/exists",
            )

            headers = {"X-Replica-Id": replica_id}

            if result.status_code == 404:
                raise HTTPException(
                    status_code=404,
                    detail="Record not found",
                    headers=headers,
                )

            response.headers.update(headers)

            return result.json()

        shard_url = shards[shard_id]

        try:
            async with traced_client(timeout=5.0) as client:
                shard_response = await client.get(
                    f"{shard_url}/internal/tables/{table}/records/{key}/exists"
                )
        except httpx.RequestError:
            raise HTTPException(
                status_code=503,
                detail="Shard unavailable",
            ) from None

        if shard_response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail="Unexpected response from shard",
            )

        return shard_response.json()

    return {
        "exists": key in records[table],
    }


@app.put("/tables/{table}/records/{key}")
async def update_record(table: str, key: str, update: ValueUpdate):
    require_topology()
    if table not in tables:
        raise HTTPException(
            status_code=404,
            detail="Table not found",
        )

    if shards:
        shard_id = hash_ring.get_shard(table, key)
        shard_url = shards[shard_id]

        try:
            async with traced_client(timeout=5.0) as client:
                shard_response = await client.put(
                    f"{shard_url}/internal/tables/{table}/records/{key}",
                    json=update.model_dump(),
                )
        except httpx.RequestError:
            raise HTTPException(
                status_code=503,
                detail="Shard unavailable",
            ) from None

        if shard_response.status_code == 503:
            raise HTTPException(
                status_code=503,
                detail=shard_response.json()["detail"],
            )

        if shard_response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Record not found",
            )

        if shard_response.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail="Unexpected response from shard",
            )

        return shard_response.json()

    if key not in records[table]:
        raise HTTPException(
            status_code=404,
            detail="Record not found",
        )

    records[table][key] = update.value

    return {
        "key": key,
        "value": records[table][key],
    }


@app.delete(
    "/tables/{table}/records/{key}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_record(table: str, key: str):
    require_topology()
    if table not in tables:
        raise HTTPException(
            status_code=404,
            detail="Table not found",
        )

    if shards:
        shard_id = hash_ring.get_shard(table, key)
        shard_url = shards[shard_id]

        try:
            async with traced_client(timeout=5.0) as client:
                shard_response = await client.delete(
                    f"{shard_url}/internal/tables/{table}/records/{key}"
                )
        except httpx.RequestError:
            raise HTTPException(
                status_code=503,
                detail="Shard unavailable",
            ) from None

        if shard_response.status_code == 503:
            raise HTTPException(
                status_code=503,
                detail=shard_response.json()["detail"],
            )

        if shard_response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail="Record not found",
            )

        if shard_response.status_code != 204:
            raise HTTPException(
                status_code=502,
                detail="Unexpected response from shard",
            )

        return Response(
            status_code=status.HTTP_204_NO_CONTENT
        )

    if key not in records[table]:
        raise HTTPException(
            status_code=404,
            detail="Record not found",
        )

    del records[table][key]

    return Response(
        status_code=status.HTTP_204_NO_CONTENT
    )


@app.post(
    "/shards/register",
    status_code=status.HTTP_201_CREATED,
)
async def register_shard(shard: ShardRegistration, response: Response):
    shard_url = str(shard.url).rstrip("/")
    replica_id = shard.replica_id or f"{shard.shard_id}-leader"
    if shard.role == "follower" and shard.replica_id is None:
        raise HTTPException(status_code=422, detail="Followers require a replica ID")
    expected = expected_shards()
    pending = shard.shard_id in staged_shards()
    if expected and shard.shard_id not in expected and not pending:
        raise HTTPException(status_code=409, detail="Unknown logical shard")
    if pending and shard_url != staged_member_url(shard.shard_id, replica_id, shard.role):
        raise HTTPException(status_code=409, detail="Invalid staged replica identity or URL")

    group = replica_sets.get(shard.shard_id, {})
    member = {"shard_id": shard.shard_id, "replica_id": replica_id,
              "role": shard.role, "url": shard_url}
    existing = group.get(replica_id)
    if existing is not None:
        if existing != member:
            raise HTTPException(status_code=409, detail="Conflicting replica registration")
        response.status_code = status.HTTP_200_OK
        return member

    if any(replica["url"] == shard_url or replica["replica_id"] == replica_id
           for members in replica_sets.values() for replica in members.values()):
        raise HTTPException(status_code=409, detail="Replica ID or URL already registered")
    if shard.role == "leader" and any(replica["role"] == "leader" for replica in group.values()):
        raise HTTPException(status_code=409, detail="Shard already has a leader")
    if len(group) >= 3 or (shard.role == "follower" and sum(
            replica["role"] == "follower" for replica in group.values()) >= 2):
        raise HTTPException(status_code=409, detail="Replica set is full")

    if topology_store is not None:
        topology_store.add_member(member)
    replica_sets.setdefault(shard.shard_id, {})[replica_id] = member
    is_active = shard.shard_id in active_membership if topology_store is not None else not pending
    if shard.role == "leader" and is_active:
        shards[shard.shard_id] = shard_url
        hash_ring.add_shard(shard.shard_id)
    return member
