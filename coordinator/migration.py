"""Online seed copy and bounded log replay; never publishes a new ring."""
import asyncio
from urllib.parse import quote

from coordinator.hash_ring import ConsistentHashRing
from coordinator.quorum import ReplicaState
from coordinator.versioning import compare_states


class MigrationCopy:
    def __init__(self, store, job, leaders, client, page_size=100):
        self.store = store
        self.job = job
        self.leaders = dict(leaders)
        self.client = client
        self.page_size = page_size
        self.old = ConsistentHashRing(virtual_nodes=100)
        self.new = ConsistentHashRing(virtual_nodes=100)
        for shard in store.snapshot()["active_shards"]:
            self.old.add_shard(shard)
        for shard in job["candidate_shards"]:
            self.new.add_shard(shard)
        self.sources = sorted(store.snapshot()["active_shards"])
        self.progress = {"phase": "watermarks", "scanned": 0, "copy_transfers": 0,
                         "replay_events": 0, "replay_transfers": 0, "offsets": {},
                         "start_offsets": {}, "replay_targets": {}}

    def save(self):
        self.store.update_progress(self.job["id"], self.progress)

    async def get(self, shard, path, params=None):
        response = await self.client.get(self.leaders[shard] + path, params=params)
        response.raise_for_status()
        return response.json()

    async def watermark(self, shard):
        payload = await self.get(shard, "/internal/replication/status")
        offset = payload["last_offset"]
        if (payload.get("role") != "leader" or payload.get("replica_id") != f"{shard}-leader"
                or type(offset) is not int or offset < 0):
            raise ValueError("Invalid source watermark")
        return offset

    async def transfer(self, source, row):
        table = row["table"]
        state = ReplicaState.model_validate(row)
        if not isinstance(table, str) or not table or state.version < 1 or not state.key:
            raise ValueError("Invalid source record")
        target = self.new.get_shard(table, state.key)
        # Ignore retained copies on non-owners, and do not move unchanged keys.
        if self.old.get_shard(table, state.key) != source or source == target:
            return False
        response = await self.client.post(self.leaders[target] + "/internal/migration/import",
                                          json={"table": table, "state": state.model_dump()})
        response.raise_for_status()
        result = response.json()
        if type(result.get("applied")) is not bool or type(result.get("sequence")) is not int or result["sequence"] < 1:
            raise ValueError("Invalid destination acknowledgement")
        return True

    async def scan(self, shard):
        cursor = None
        while True:
            params = {"limit": self.page_size}
            if cursor is not None:
                params.update(after_table=cursor[0], after_key=cursor[1])
            page = await self.get(shard, "/internal/migration/scan", params)
            rows = page["records"]
            if not isinstance(rows, list) or len(rows) > self.page_size:
                raise ValueError("Invalid scan page")
            last = cursor
            for row in rows:
                pair = (row["table"], row["key"])
                if last is not None and pair <= last:
                    raise ValueError("Non-increasing scan cursor")
                last = pair
                self.progress["scanned"] += 1
                if await self.transfer(shard, row):
                    self.progress["copy_transfers"] += 1
            next_cursor = page["next_cursor"]
            if next_cursor is not None and (not rows or next_cursor != list(last)):
                raise ValueError("Invalid next cursor")
            self.save()
            if next_cursor is None:
                break
            cursor = last
            await asyncio.sleep(0)

    async def replay(self, shard, stop):
        offset = self.progress["offsets"][shard]
        if stop < offset:
            raise ValueError("Source log went backwards")
        while offset < stop:
            page = await self.get(shard, "/internal/replication/log",
                                  {"after": offset, "limit": min(self.page_size, stop - offset)})
            events = page["events"]
            if (not events or len(events) > min(self.page_size, stop - offset)
                    or [event["sequence"] for event in events] != list(range(offset+1, offset+len(events)+1))
                    or page["next_offset"] != offset + len(events)):
                raise ValueError("Source log gap or invalid page")
            for event in events:
                self.progress["replay_events"] += 1
                if await self.transfer(shard, event):
                    self.progress["replay_transfers"] += 1
            offset = page["next_offset"]
            self.progress["offsets"][shard] = offset
            self.save()
            await asyncio.sleep(0)

    async def run(self):
        for shard in self.sources:
            offset = await self.watermark(shard)
            self.progress["start_offsets"][shard] = offset
            self.progress["offsets"][shard] = offset
        self.progress["phase"] = "scanning"
        self.save()
        for shard in self.sources:
            await self.scan(shard)
        self.progress["phase"] = "replaying"
        for shard in self.sources:
            self.progress["replay_targets"][shard] = await self.watermark(shard)
        self.save()
        for shard in self.sources:
            await self.replay(shard, self.progress["replay_targets"][shard])
        self.progress["phase"] = "prepared"
        self.store.prepare_migration(self.job["id"], self.progress)


class MigrationFinalize(MigrationCopy):
    """Finish replay under durable generation fences, verify, then let caller publish."""
    def __init__(self, store, job, leaders, client, groups):
        super().__init__(store, job, leaders, client)
        self.progress = job["progress"]
        self.groups = groups

    async def fence(self, rollback=False):
        # All participants (including a departing or incoming group) advance.
        # CAS plus job identity prevents delayed commands undoing a later fence.
        async def one(shard):
            response = await self.client.post(self.leaders[shard] + "/internal/migration/fence", json={
                "source_generation": self.job["source_generation"], "job_id": self.job["id"],
                "rollback": rollback,
            })
            response.raise_for_status()
            expected = self.job["source_generation"] + (0 if rollback else 1)
            if response.json().get("generation") != expected:
                raise ValueError("Fence generation mismatch")
        results = await asyncio.gather(*(one(s) for s in sorted(self.leaders)), return_exceptions=True)
        if any(isinstance(r, BaseException) for r in results):
            raise ValueError("One or more generation fences unconfirmed")

    async def verify(self, source):
        cursor = None
        while True:
            params = {"limit": self.page_size}
            if cursor is not None:
                params.update(after_table=cursor[0], after_key=cursor[1])
            page = await self.get(source, "/internal/migration/scan", params)
            last = cursor
            for row in page["records"]:
                table, key = row["table"], row["key"]
                pair = (table, key)
                if last is not None and pair <= last:
                    raise ValueError("Invalid verification cursor")
                last = pair
                target = self.new.get_shard(table, key)
                if self.old.get_shard(table, key) != source or target == source:
                    continue
                state = ReplicaState.model_validate(row).model_dump()
                path = f"/internal/tables/{quote(table, safe='')}/records/{quote(key, safe='')}/state"
                async def matches(member):
                    result = await self.client.get(member["url"] + path)
                    result.raise_for_status()
                    return compare_states(ReplicaState.model_validate(result.json()).model_dump(), state) == 0
                if not all(await asyncio.gather(*(matches(m) for m in self.groups[target]))):
                    raise ValueError("Destination state differs from source")
                self.progress["verified_keys"] += 1
            self.save()
            if page["next_cursor"] is None:
                break
            if last is None or last == cursor or list(last) != page["next_cursor"]:
                raise ValueError("Invalid verification cursor")
            cursor = last

    async def finish(self):
        self.progress["phase"] = "fencing"
        self.save()
        await self.fence()
        self.progress["phase"] = "final_replay"
        for source in self.sources:
            self.progress["replay_targets"][source] = await self.watermark(source)
        self.save()
        for source in self.sources:
            await self.replay(source, self.progress["replay_targets"][source])
        self.progress.update(phase="verifying", verified_keys=0)
        self.save()
        for source in self.sources:
            await self.verify(source)
        async def ready(member):
            health, readiness = await asyncio.gather(
                self.client.get(member["url"] + "/health"),
                self.client.get(member["url"] + "/ready"),
            )
            health.raise_for_status()
            readiness.raise_for_status()
            identity = health.json()
            return (identity.get("status") == "ok" and readiness.json().get("status") == "ready"
                    and all(identity.get(k) == member[k] for k in ("shard_id", "replica_id", "role")))
        if not all(await asyncio.gather(*(ready(m) for shard in self.job["candidate_shards"] for m in self.groups[shard]))):
            raise ValueError("Candidate replica not ready")
        self.progress["phase"] = "verified"
        self.save()
