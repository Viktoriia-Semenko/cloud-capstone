import asyncio
import logging

import httpx

from shard.storage import SQLiteStore


logger = logging.getLogger(__name__)


class FollowerReplication:
    def __init__(
        self,
        store: SQLiteStore,
        leader_url: str,
        poll_interval: float = 0.25,
        batch_size: int = 100,
    ):
        if poll_interval <= 0 or not 1 <= batch_size <= 1000:
            raise ValueError("Invalid replication configuration")

        self.store = store
        self.leader_url = leader_url.rstrip("/")
        self.poll_interval = poll_interval
        self.batch_size = batch_size
        self.startup_offset = store.replication_offset()
        self.last_error: str | None = None

    async def sync_once(self, client: httpx.AsyncClient) -> int:
        offset = await asyncio.to_thread(self.store.replication_offset)

        response = await client.get(
            f"{self.leader_url}/internal/replication/log",
            params={"after": offset, "limit": self.batch_size},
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

        return len(events)

    async def run(self):
        logger.info("Replication starts at offset %s", self.startup_offset)

        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            while True:
                try:
                    count = await self.sync_once(client)
                    self.last_error = None
                except Exception as exc:
                    message = str(exc)

                    if message != self.last_error:
                        logger.warning("Replication retry: %s", message)

                    self.last_error = message
                    count = 0

                if count < self.batch_size:
                    await asyncio.sleep(self.poll_interval)
