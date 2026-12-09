"""Durable coordinator catalogue and routing state (single coordinator process)."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class TopologyStore:
    def __init__(self, path, initial_shards, allowed_shards):
        self.path = Path(path)
        self.allowed = set(allowed_shards)
        initial = sorted(set(initial_shards))
        if not initial or not set(initial) <= self.allowed:
            raise ValueError("Persistent topology requires configured initial shards")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS catalogue (name TEXT PRIMARY KEY, partition_key TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS members (replica_id TEXT PRIMARY KEY, member TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS topology (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL, active TEXT NOT NULL, migration TEXT)")
            db.execute("INSERT OR IGNORE INTO topology VALUES (1, 1, ?, NULL)", (json.dumps(initial),))
            self._read(db)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _read(self, db):
        generation, raw, migration = db.execute("SELECT generation, active, migration FROM topology WHERE id=1").fetchone()
        active = json.loads(raw)
        if not active or not set(active) <= self.allowed or len(active) != len(set(active)):
            raise ValueError("Persisted topology conflicts with configured shard identities")
        return {"generation": generation, "active_shards": active,
                "migration": json.loads(migration) if migration else None}

    def snapshot(self):
        with self.transaction() as db:
            return self._read(db)

    def load(self):
        with self.transaction() as db:
            state = self._read(db)
            tables = {name: {"name": name, "partition_key": key}
                      for name, key in db.execute("SELECT name, partition_key FROM catalogue")}
            members = [json.loads(raw) for raw, in db.execute("SELECT member FROM members ORDER BY replica_id")]
            if any(member["shard_id"] not in self.allowed for member in members):
                raise ValueError("Persisted replica is no longer configured")
            return state, tables, members

    def add_table(self, name, partition_key):
        with self.transaction() as db:
            return db.execute("INSERT OR IGNORE INTO catalogue VALUES (?, ?)", (name, partition_key)).rowcount == 1

    def add_member(self, member):
        with self.transaction() as db:
            db.execute("INSERT INTO members VALUES (?, ?)", (member["replica_id"], json.dumps(member, sort_keys=True)))

    def begin_migration(self, job_id, candidate):
        candidate = sorted(set(candidate))
        with self.transaction() as db:
            state = self._read(db)
            if not candidate or not set(candidate) <= self.allowed or candidate == state["active_shards"]:
                raise ValueError("Invalid candidate membership")
            if state["migration"] and state["migration"]["status"] in {"copying", "prepared", "finalizing"}:
                raise ValueError("Migration already running")
            job = {"id": job_id, "status": "copying", "source_generation": state["generation"],
                   "candidate_generation": state["generation"] + 1, "candidate_shards": candidate,
                   "progress": {}}
            db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))
            return job

    def update_progress(self, job_id, progress):
        with self.transaction() as db:
            job = self._running_job(db, job_id)
            job["progress"] = progress
            db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))

    def _running_job(self, db, job_id):
        state = self._read(db)
        job = state["migration"]
        if not job or job["id"] != job_id or job["status"] not in {"copying", "finalizing"} or job["source_generation"] != state["generation"]:
            raise ValueError("No matching migration for active generation")
        return job

    def prepare_migration(self, job_id, progress):
        """Seed and bounded replay complete; NOT a cutover or final verification."""
        with self.transaction() as db:
            job = self._running_job(db, job_id)
            job["status"] = "prepared"
            job["progress"] = progress
            db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))

    def begin_finalization(self, job_id):
        with self.transaction() as db:
            state = self._read(db)
            job = state["migration"]
            if not job or job["id"] != job_id or job["status"] != "prepared" or job["source_generation"] != state["generation"]:
                raise ValueError("Migration is not prepared")
            job["status"] = "finalizing"
            job["progress"]["phase"] = "fencing"
            db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))
            return job

    def mark_fences_restored(self, job_id):
        with self.transaction() as db:
            job = self._read(db)["migration"]
            if not job or job["id"] != job_id or job["status"] != "aborted":
                raise ValueError("No matching aborted migration")
            job["fences_restored"] = True
            db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))

    def abort_migration(self, job_id, reason):
        with self.transaction() as db:
            job = self._running_job(db, job_id)
            job["status"] = "aborted"
            job["reason"] = reason
            db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))

    def commit_migration(self, job_id):
        """Publish only a finalizing job whose durable progress reached verification."""
        with self.transaction() as db:
            job = self._running_job(db, job_id)
            if job["status"] != "finalizing" or job["progress"].get("phase") != "verified":
                raise ValueError("Migration has not been verified")
            job["status"] = "committed"
            db.execute("UPDATE topology SET generation=?, active=?, migration=? WHERE id=1",
                       (job["candidate_generation"], json.dumps(job["candidate_shards"]), json.dumps(job)))
            return job

    def recover_interrupted(self):
        """Abort an uncommitted copy; source ring remains authoritative. Retry from scratch."""
        with self.transaction() as db:
            state = self._read(db)
            job = state["migration"]
            if job and job["status"] in {"copying", "prepared", "finalizing"}:
                job["status"] = "aborted"
                job["reason"] = "coordinator_restart"
                db.execute("UPDATE topology SET migration=? WHERE id=1", (json.dumps(job),))
