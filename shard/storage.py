import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from coordinator.versioning import (
    MAX_TIMESTAMP, canonical_json, compare_states, valid_origin, validate_timestamp,
)


class RecordExists(Exception):
    pass


class RecordMissing(Exception):
    pass


class StaleGeneration(Exception):
    pass


class SQLiteStore:
    def __init__(self, path: str, origin: str = "shard-1"):
        if not valid_origin(origin):
            raise ValueError("Invalid shard origin")
        self.path = path
        self.origin = origin
        Path(path).parent.mkdir(parents=True, exist_ok=True)

        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")

            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS records (
                    table_name TEXT NOT NULL,
                    record_key TEXT NOT NULL,
                    value_json TEXT,
                    version INTEGER NOT NULL CHECK(version > 0),
                    deleted INTEGER NOT NULL CHECK(deleted IN (0, 1)),
                    PRIMARY KEY (table_name, record_key)
                );
                CREATE TABLE IF NOT EXISTS events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    table_name TEXT NOT NULL,
                    record_key TEXT NOT NULL,
                    operation TEXT NOT NULL CHECK(operation IN ('CREATE','UPDATE','DELETE')),
                    value_json TEXT,
                    version INTEGER NOT NULL CHECK(version > 0),
                    created_at REAL
                );
                CREATE TABLE IF NOT EXISTS replication_progress (
                    id INTEGER PRIMARY KEY CHECK(id = 1),
                    last_offset INTEGER NOT NULL CHECK(last_offset >= 0)
                );
                CREATE TABLE IF NOT EXISTS write_fence (
                    id INTEGER PRIMARY KEY CHECK(id = 1),
                    generation INTEGER NOT NULL,
                    job_id TEXT NOT NULL
                );
                INSERT OR IGNORE INTO write_fence VALUES (1, 1, '');
                CREATE TABLE IF NOT EXISTS cancelled_fences (job_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS applied_event_receipts (
                    sequence INTEGER PRIMARY KEY,
                    digest TEXT NOT NULL
                );
                INSERT OR IGNORE INTO replication_progress(id, last_offset)
                VALUES (1, 0);
            """
            )

            # Existing M3 events have no trustworthy creation time; keep NULL.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(events)")}
            if "created_at" not in columns:
                db.execute("ALTER TABLE events ADD COLUMN created_at REAL")

        # Upgrade both tables atomically; integer versions are synthetic order,
        # not historical wall-clock timestamps. Keep offsets and lag timestamps.
        with self._transaction() as db:
            for table in ("records", "events"):
                columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                for name, kind in (("timestamp_ns", "INTEGER"), ("origin", "TEXT"),
                                   ("timestamp_legacy", "INTEGER")):
                    if name not in columns:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                db.execute(
                    f"UPDATE {table} SET timestamp_ns=version, origin=?, timestamp_legacy=1 "
                    "WHERE timestamp_ns IS NULL AND origin IS NULL AND timestamp_legacy IS NULL",
                    (self.origin,),
                )

            # Integer versions are local counters, not globally unique identities.
            # A key can return from another owner with the same counter and a
            # newer LWW identity. Preserve the log sequence and existing offsets.
            for index in db.execute("PRAGMA index_list(events)").fetchall():
                if index["origin"] == "u" and index["unique"]:
                    columns = [r["name"] for r in db.execute(
                        "SELECT name FROM pragma_index_info(?)", (index["name"],)
                    )]
                    if columns == ["table_name", "record_key", "version"]:
                        db.execute("ALTER TABLE events RENAME TO events_before_migration")
                        db.execute("""
                            CREATE TABLE events (
                                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                                table_name TEXT NOT NULL, record_key TEXT NOT NULL,
                                operation TEXT NOT NULL CHECK(operation IN ('CREATE','UPDATE','DELETE')),
                                value_json TEXT, version INTEGER NOT NULL CHECK(version > 0),
                                created_at REAL, timestamp_ns INTEGER, origin TEXT,
                                timestamp_legacy INTEGER
                            )
                        """)
                        fields = ("sequence, table_name, record_key, operation, value_json, version, "
                                  "created_at, timestamp_ns, origin, timestamp_legacy")
                        db.execute(f"INSERT INTO events({fields}) SELECT {fields} "
                                   "FROM events_before_migration ORDER BY sequence")
                        db.execute("DROP TABLE events_before_migration")
                        break

    def scan_states(self, after: tuple[str, str] | None = None, limit: int = 100):
        """Keyset pagination, including tombstones; callers must replay concurrent writes."""
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid scan limit")
        with closing(self._connect()) as db:
            if after is None:
                rows = db.execute(
                    "SELECT * FROM records ORDER BY table_name, record_key LIMIT ?", (limit + 1,)
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM records WHERE (table_name, record_key) > (?, ?) "
                    "ORDER BY table_name, record_key LIMIT ?", (*after, limit + 1)
                ).fetchall()
        page = rows[:limit]
        return {
            "records": [{"table": row["table_name"], **self._state(row, row["record_key"])}
                        for row in page],
            "next_cursor": ([page[-1]["table_name"], page[-1]["record_key"]]
                            if len(rows) > limit else None),
        }

    def import_state(self, table: str, state: dict[str, Any]):
        """Atomically import a winning state and append a destination-local log entry."""
        key = state["key"]
        if not isinstance(table, str) or not table.strip() or not isinstance(key, str) or not key.strip():
            raise ValueError("Invalid migration table or key")
        if type(state["version"]) is not int or not 1 <= state["version"] <= MAX_TIMESTAMP:
            raise ValueError("Invalid migration version")
        timestamp, origin, legacy = validate_timestamp(state)
        deleted, value = state["deleted"], state["value"]
        if type(deleted) is not bool or (deleted and value is not None) or (not deleted and not isinstance(value, dict)):
            raise ValueError("Invalid migration value")
        payload = None if deleted else canonical_json(value)
        with self._transaction() as db:
            row = db.execute("SELECT * FROM records WHERE table_name=? AND record_key=?", (table, key)).fetchone()
            current = self._state(row, key)
            comparison = compare_states(state, current)
            if comparison <= 0:
                # Retry after a timeout must still wait for destination durability.
                sequence = db.execute("SELECT COALESCE(MAX(sequence), 0) FROM events").fetchone()[0]
                return {"applied": False, "sequence": sequence}
            operation = "DELETE" if deleted else "CREATE" if current["deleted"] else "UPDATE"
            self._apply_event(db, {**state, "table": table, "operation": operation})
            cursor = db.execute("""
                INSERT INTO events(table_name, record_key, operation, value_json, version, created_at,
                                   timestamp_ns, origin, timestamp_legacy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (table, key, operation, payload, state["version"], time.time(), timestamp, origin, int(legacy)))
            return {"applied": True, "sequence": cursor.lastrowid}

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")

        return db

    @contextmanager
    def _transaction(self):
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")

            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _state(row, key: str) -> dict[str, Any]:
        if row is None:
            return {"key": key, "value": None, "version": 0, "deleted": True,
                    "timestamp_ns": 0, "origin": "", "timestamp_legacy": False}

        return {
            "key": key,
            "value": (
                json.loads(row["value_json"])
                if row["value_json"] is not None
                else None
            ),
            "version": row["version"],
            "deleted": bool(row["deleted"]),
            "timestamp_ns": row["timestamp_ns"],
            "origin": row["origin"],
            "timestamp_legacy": bool(row["timestamp_legacy"]),
        }

    def read_state(self, table: str, key: str) -> dict[str, Any]:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM records WHERE table_name=? AND record_key=?",
                (table, key),
            ).fetchone()

        return self._state(row, key)

    def fence_generation(self, source: int, job_id: str, *, rollback: bool = False):
        """CAS fence in the same SQLite write lock as client mutations."""
        with self._transaction() as db:
            generation, owner = db.execute("SELECT generation, job_id FROM write_fence WHERE id=1").fetchone()
            if rollback:
                if generation == source:
                    db.execute("INSERT OR IGNORE INTO cancelled_fences VALUES (?)", (job_id,))
                    return generation
                if generation != source + 1 or owner != job_id:
                    raise StaleGeneration
                db.execute("INSERT OR IGNORE INTO cancelled_fences VALUES (?)", (job_id,))
                target, owner = source, ""
            else:
                if db.execute("SELECT 1 FROM cancelled_fences WHERE job_id=?", (job_id,)).fetchone():
                    raise StaleGeneration
                if generation == source + 1 and owner == job_id:
                    return generation
                if generation != source:
                    raise StaleGeneration
                target, owner = source + 1, job_id
            db.execute("UPDATE write_fence SET generation=?, job_id=? WHERE id=1", (target, owner))
            return target

    def write_generation(self):
        with closing(self._connect()) as db:
            return db.execute("SELECT generation FROM write_fence WHERE id=1").fetchone()[0]

    def mutate(
        self,
        table: str,
        key: str,
        operation: str,
        value: dict[str, Any] | None = None,
        generation: int | None = None,
    ):
        if operation not in {"CREATE", "UPDATE", "DELETE"}:
            raise ValueError("Unknown operation")

        if operation != "DELETE" and not isinstance(value, dict):
            raise ValueError("CREATE and UPDATE require an object value")

        deleted = operation == "DELETE"
        payload = (
            None if deleted else json.dumps(value, ensure_ascii=False, allow_nan=False)
        )

        with self._transaction() as db:
            if generation is not None and generation != db.execute("SELECT generation FROM write_fence WHERE id=1").fetchone()[0]:
                raise StaleGeneration
            row = db.execute(
                "SELECT * FROM records WHERE table_name=? AND record_key=?",
                (table, key),
            ).fetchone()

            state = self._state(row, key)
            exists = not state["deleted"]

            if operation == "CREATE" and exists:
                raise RecordExists

            if operation != "CREATE" and not exists:
                raise RecordMissing

            version = state["version"] + 1
            timestamp = max(time.time_ns(), state["timestamp_ns"] + 1)
            if timestamp > MAX_TIMESTAMP:
                raise ValueError("Timestamp exceeds SQLite integer range")

            db.execute(
                """
                INSERT INTO records(table_name, record_key, value_json, version, deleted,
                                    timestamp_ns, origin, timestamp_legacy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(table_name, record_key) DO UPDATE SET
                    value_json=excluded.value_json, version=excluded.version,
                    deleted=excluded.deleted, timestamp_ns=excluded.timestamp_ns,
                    origin=excluded.origin, timestamp_legacy=excluded.timestamp_legacy
            """,
                (table, key, payload, version, int(deleted), timestamp, self.origin, 0),
            )

            cursor = db.execute(
                """
                INSERT INTO events(table_name, record_key, operation, value_json, version, created_at,
                                   timestamp_ns, origin, timestamp_legacy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (table, key, operation, payload, version, time.time(), timestamp, self.origin, 0),
            )

            sequence = cursor.lastrowid

        return {
            "sequence": sequence,
            "table": table,
            "key": key,
            "operation": operation,
            "value": None if deleted else value,
            "version": version,
            "deleted": deleted,
            "timestamp_ns": timestamp,
            "origin": self.origin,
            "timestamp_legacy": False,
        }

    def read_events(self, after: int = 0, limit: int = 100, *, telemetry: bool = False) -> dict[str, Any]:
        with closing(self._connect()) as db:
            db.execute("BEGIN")  # One consistent snapshot for page and backlog.
            rows = db.execute(
                "SELECT * FROM events WHERE sequence > ? ORDER BY sequence LIMIT ?",
                (after, limit),
            ).fetchall()
            next_offset = rows[-1]["sequence"] if rows else after
            lag = None
            if telemetry:
                latest = db.execute("SELECT COALESCE(MAX(sequence), 0) FROM events").fetchone()[0]
                pending = db.execute(
                    "SELECT created_at FROM events WHERE sequence > ? ORDER BY sequence LIMIT 1",
                    (next_offset,),
                ).fetchone()
                if latest >= next_offset:
                    age = (0.0 if pending is None else
                           None if pending["created_at"] is None else
                           max(0.0, time.time() - pending["created_at"]))
                    lag = {"events": latest - next_offset, "seconds": age}

        events = [
            {
                "sequence": row["sequence"],
                "table": row["table_name"],
                "key": row["record_key"],
                "operation": row["operation"],
                "value": (
                    json.loads(row["value_json"])
                    if row["value_json"] is not None
                    else None
                ),
                "version": row["version"],
                "deleted": row["operation"] == "DELETE",
                "timestamp_ns": row["timestamp_ns"],
                "origin": row["origin"],
                "timestamp_legacy": bool(row["timestamp_legacy"]),
            }
            for row in rows
        ]

        result = {"events": events, "next_offset": next_offset}
        if telemetry:
            result["lag"] = lag
        return result

    def check_storage(self) -> None:
        # Bounded read-only queries; no table scans or synthetic writes.
        with closing(self._connect()) as db:
            db.execute("SELECT record_key FROM records LIMIT 1").fetchone()
            db.execute("SELECT sequence FROM events ORDER BY sequence DESC LIMIT 1").fetchone()
            if db.execute("SELECT last_offset FROM replication_progress WHERE id=1").fetchone() is None:
                raise sqlite3.DatabaseError("Missing replication progress")

    def live_record_count(self) -> int:
        with closing(self._connect()) as db:
            return db.execute("SELECT COUNT(*) FROM records WHERE deleted=0").fetchone()[0]

    def latest_sequence(self) -> int:
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM events"
            ).fetchone()[0]

    def replication_offset(self) -> int:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT last_offset FROM replication_progress WHERE id=1"
            ).fetchone()

        return row["last_offset"]

    def apply_events(self, events: list[dict[str, Any]]) -> int:
        with self._transaction() as db:
            offset = db.execute(
                "SELECT last_offset FROM replication_progress WHERE id=1"
            ).fetchone()["last_offset"]

            for event in events:
                sequence = event["sequence"]

                if type(sequence) is not int or sequence < 1:
                    raise ValueError("Invalid event sequence")

                if sequence <= offset:
                    receipt = db.execute(
                        "SELECT digest FROM applied_event_receipts WHERE sequence=?", (sequence,)
                    ).fetchone()
                    if receipt is not None:
                        if receipt["digest"] != self._event_digest(event):
                            raise ValueError("Conflicting replay for applied sequence")
                    else:
                        # Pre-M4.2 offsets have no receipts. Check the current
                        # identity for corruption but never reapply old offsets.
                        self._apply_event(db, event, replay_only=True)
                    continue

                if sequence != offset + 1:
                    raise ValueError("Replication log contains a gap")

                self._apply_event(db, event)
                db.execute("INSERT INTO applied_event_receipts(sequence, digest) VALUES (?, ?)",
                           (sequence, self._event_digest(event)))
                offset = sequence

            db.execute(
                "UPDATE replication_progress SET last_offset=? WHERE id=1",
                (offset,),
            )

        return offset

    @staticmethod
    def _event_digest(event):
        fields = ("sequence", "table", "key", "operation", "value", "version", "deleted",
                  "timestamp_ns", "origin", "timestamp_legacy")
        return hashlib.sha256(canonical_json([event[f] for f in fields]).encode()).hexdigest()

    def _apply_event(self, db, event: dict[str, Any], *, replay_only=False) -> None:
        table = event["table"]
        key = event["key"]
        version = event["version"]
        operation = event["operation"]
        deleted = event["deleted"]
        value = event["value"]

        if not isinstance(table, str) or not isinstance(key, str):
            raise ValueError("Invalid table or key")

        if type(version) is not int or version < 1:
            raise ValueError("Invalid record version")

        timestamp, origin, legacy = validate_timestamp(event)

        if operation not in {"CREATE", "UPDATE", "DELETE"}:
            raise ValueError("Invalid replication operation")

        if type(deleted) is not bool or deleted != (operation == "DELETE"):
            raise ValueError("Invalid deletion marker")

        if (deleted and value is not None) or (
            not deleted and not isinstance(value, dict)
        ):
            raise ValueError("Invalid replicated value")

        row = db.execute(
            "SELECT * FROM records WHERE table_name=? AND record_key=?",
            (table, key),
        ).fetchone()

        state = self._state(row, key)

        # The log sequence must be contiguous, but per-key counters can
        # differ across origins. A stale valid event still advances the offset.
        comparison = compare_states(event, state)
        if replay_only or comparison <= 0:
            return

        payload = (
            None if deleted else json.dumps(value, ensure_ascii=False, allow_nan=False)
        )

        db.execute(
            """
            INSERT INTO records(table_name, record_key, value_json, version, deleted,
                                    timestamp_ns, origin, timestamp_legacy)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(table_name, record_key) DO UPDATE SET
                value_json=excluded.value_json,
                version=excluded.version,
                deleted=excluded.deleted, timestamp_ns=excluded.timestamp_ns,
                    origin=excluded.origin, timestamp_legacy=excluded.timestamp_legacy
            """,
            (table, key, payload, version, int(deleted), timestamp, origin, int(legacy)),
        )


    def repair_state(self, table: str, key: str, state: dict[str, Any]) -> bool:
        version = state["version"]
        deleted = state["deleted"]
        value = state["value"]

        if state.get("key") != key:
            raise ValueError("Repair key does not match")
        if type(version) is not int or version < 1:
            raise ValueError("Invalid repair version")

        timestamp, origin, legacy = validate_timestamp(state)

        if type(deleted) is not bool or deleted != (value is None):
            raise ValueError("Invalid repair state")

        if not deleted and not isinstance(value, dict):
            raise ValueError("Invalid repair value")

        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM records WHERE table_name=? AND record_key=?",
                (table, key),
            ).fetchone()
            current = self._state(row, key)

            if compare_states(state, current) <= 0:
                return False

            payload = (
                None if deleted else json.dumps(value, ensure_ascii=False, allow_nan=False)
            )

            db.execute(
                """
                INSERT INTO records(table_name, record_key, value_json, version, deleted,
                                    timestamp_ns, origin, timestamp_legacy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(table_name, record_key) DO UPDATE SET
                    value_json=excluded.value_json, version=excluded.version,
                    deleted=excluded.deleted, timestamp_ns=excluded.timestamp_ns,
                    origin=excluded.origin, timestamp_legacy=excluded.timestamp_legacy
                """,
                (table, key, payload, version, int(deleted), timestamp, origin, int(legacy)),
            )

        return True
