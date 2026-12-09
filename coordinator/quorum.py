import asyncio
import os
from dataclasses import dataclass
from typing import Any

import httpx

from coordinator.versioning import compare_states, validate_timestamp, version_order
from observability.tracing import traced_client
from fastapi import HTTPException
from pydantic import BaseModel, StrictBool, StrictInt, ValidationError, model_validator


@dataclass(frozen=True)
class QuorumConfig:
    writes: int = 1
    reads: int = 3

    def __post_init__(self):
        if not 1 <= self.writes <= 3 or not 1 <= self.reads <= 3:
            raise ValueError("W and R must be between 1 and 3")

        if self.writes + self.reads <= 3:
            raise ValueError("Strict quorum requires W + R > 3")

    @classmethod
    def from_env(cls):
        return cls(
            writes=int(os.getenv("WRITE_QUORUM", "1")),
            reads=int(os.getenv("READ_QUORUM", "3")),
        )


class ReplicaState(BaseModel):
    key: str
    value: dict[str, Any] | None
    version: StrictInt
    deleted: StrictBool
    timestamp_ns: StrictInt
    origin: str
    timestamp_legacy: StrictBool

    @model_validator(mode="after")
    def validate_state(self):
        if self.version < 0 or (self.version == 0 and not self.deleted):
            raise ValueError("Invalid version")

        if self.deleted != (self.value is None):
            raise ValueError("Invalid deletion state")

        validate_timestamp(self.model_dump())
        return self


async def fetch_state(client, replica, path, key):
    try:
        result = await client.get(replica["url"] + path + "/state")
        result.raise_for_status()
        state = ReplicaState.model_validate(result.json())

        if state.key == key:
            return replica, state
    except (httpx.HTTPError, ValidationError, ValueError):
        pass

    return None


async def repair_replica(client, replica, path, newest):
    if replica["role"] != "follower":
        return None

    try:
        result = await client.put(
            replica["url"] + path + "/repair",
            json=newest.model_dump(),
        )
        result.raise_for_status()

        if result.json().get("repaired") is True:
            return replica["replica_id"]
    except (httpx.HTTPError, ValueError):
        pass

    return None


async def read_quorum(members, path, key, count):
    async with traced_client(timeout=2.0, trust_env=False) as client:
        responses = await asyncio.gather(
            *(fetch_state(client, replica, path, key) for replica in members[:count])
        )
        states = [item for item in responses if item is not None]

        for replica in members[count:]:
            if len(states) >= count:
                break

            result = await fetch_state(client, replica, path, key)

            if result is not None:
                states.append(result)

        if len(states) < count:
            raise HTTPException(status_code=503, detail="Read quorum unavailable")

        try:
            by_identity = {}
            for _, state in states:
                payload = state.model_dump()
                identity = version_order(payload)
                if identity in by_identity:
                    compare_states(payload, by_identity[identity])
                by_identity[identity] = payload
            newest = max((state for _, state in states),
                         key=lambda state: version_order(state.model_dump()))
            stale = [replica for replica, state in states
                     if compare_states(state.model_dump(), newest.model_dump()) < 0]
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="Conflicting replica versions") from exc

        repairs = await asyncio.gather(
            *(repair_replica(client, replica, path, newest) for replica in stale)
        )

    headers = {
        "X-Quorum-Replicas": ",".join(replica["replica_id"] for replica, _ in states),
        "X-Record-Version": str(newest.version),
        "X-Record-Timestamp-Ns": str(newest.timestamp_ns),
        "X-Record-Timestamp-Legacy": str(newest.timestamp_legacy).lower(),
        "X-Repaired-Replicas": ",".join(item for item in repairs if item),
    }

    return newest, headers
