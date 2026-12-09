import asyncio
import logging
import math
import time

import httpx

from observability.tracing import traced_client, trace_scope, log_event

from shard.storage import SQLiteStore


class FollowerReplication:
    def __init__(
        self,
        store: SQLiteStore,
        leader_url: str,
        poll_interval: float = 0.25,
        batch_size: int = 100,
        shard_id: str = "",
        replica_id: str = "",
    ):
        if poll_interval <= 0 or not 1 <= batch_size <= 1000:
            raise ValueError("Invalid replication configuration")

        self.store = store
        self.leader_url = leader_url.rstrip("/")
        self.poll_interval = poll_interval
        self.batch_size = batch_size
        self.startup_offset = store.replication_offset()
        self.last_error: str | None = None
        self._lag_sample = None
        self.identity = {"shard_id": shard_id, "replica_id": replica_id}

    async def sync_once(self, client: httpx.AsyncClient) -> int:
        # Invalidate on a failed or incomplete sync, but keep the previous sample
        # while a normal poll is in progress.
        try:
            return await self._sync_once(client)
        except Exception:
            self._lag_sample = None
            raise

    def lag_snapshot(self, max_age: float = 5.0):
        sample = self._lag_sample
        if sample is None or time.monotonic() - sample[0] > max_age:
            return None, None
        return sample[1], sample[2]

    async def _sync_once(self, client: httpx.AsyncClient) -> int:
        offset = await asyncio.to_thread(self.store.replication_offset)

        response = await client.get(
            f"{self.leader_url}/internal/replication/log",
            params={"after": offset, "limit": self.batch_size, "telemetry": "true"},
        )
        response.raise_for_status()

        page = response.json()
        events = page["events"]
        sequences = [event["sequence"] for event in events]
        expected = list(range(offset + 1, offset + len(events) + 1))

        if sequences != expected or page["next_offset"] != offset + len(events):
            raise ValueError("Invalid replication log page")

        if events:
            await asyncio.to_thread(self.store.apply_events, events)

        # The leader reports backlog after this page; publish only after durable apply.
        lag = page.get("lag")
        self._lag_sample = None
        if isinstance(lag, dict):
            count, seconds = lag.get("events"), lag.get("seconds")
            if type(count) is int and count >= 0:
                if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
                    seconds = None
                self._lag_sample = (time.monotonic(), count, seconds)
        return len(events)

    async def run(self):
        log_event("replication_started", "shard", **self.identity, offset=self.startup_offset)

        async with traced_client(timeout=2.0, trust_env=False) as client:
            while True:
                with trace_scope():
                    try:
                        count = await self.sync_once(client)
                        if self.last_error is not None:
                            log_event("replication_recovered", "shard", **self.identity)
                        self.last_error = None
                        if count:
                            log_event("replication_applied", "shard", **self.identity, event_count=count)
                    except Exception as exc:
                        error_type = type(exc).__name__
                        if error_type != self.last_error:
                            log_event("replication_retry", "shard", **self.identity,
                                      level=logging.WARNING, error_type=error_type)
                        self.last_error = error_type
                        count = 0

                if count < self.batch_size:
                    await asyncio.sleep(self.poll_interval)
