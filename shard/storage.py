import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any


class RecordExists(Exception):
    pass


class RecordMissing(Exception):
    pass


class SQLiteStore:
    def __init__(self, path: str):
        self.path = path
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
                    created_at REAL,
                    UNIQUE(table_name, record_key, version)
                );
                CREATE TABLE IF NOT EXISTS replication_progress (
                    id INTEGER PRIMARY KEY CHECK(id = 1),
                    last_offset INTEGER NOT NULL CHECK(last_offset >= 0)
                );
                INSERT OR IGNORE INTO replication_progress(id, last_offset)
                VALUES (1, 0);
            """
            )

            # Existing M3 events have no trustworthy creation time; keep NULL.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(events)")}
            if "created_at" not in columns:
                db.execute("ALTER TABLE events ADD COLUMN created_at REAL")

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
            return {"key": key, "value": None, "version": 0, "deleted": True}

        return {
            "key": key,
            "value": (
                json.loads(row["value_json"])
                if row["value_json"] is not None
                else None
            ),
            "version": row["version"],
            "deleted": bool(row["deleted"]),
        }

    def read_state(self, table: str, key: str) -> dict[str, Any]:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM records WHERE table_name=? AND record_key=?",
                (table, key),
            ).fetchone()

        return self._state(row, key)

    def mutate(
        self,
        table: str,
        key: str,
        operation: str,
        value: dict[str, Any] | None = None,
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

            db.execute(
                """
                INSERT INTO records(table_name, record_key, value_json, version, deleted)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(table_name, record_key) DO UPDATE SET
                    value_json=excluded.value_json, version=excluded.version, deleted=excluded.deleted
            """,
                (table, key, payload, version, int(deleted)),
            )

            cursor = db.execute(
                """
                INSERT INTO events(table_name, record_key, operation, value_json, version, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """,
                (table, key, operation, payload, version, time.time()),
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
            }
            for row in rows
        ]

        result = {"events": events, "next_offset": next_offset}
        if telemetry:
            result["lag"] = lag
        return result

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
                    continue

                if sequence != offset + 1:
                    raise ValueError("Replication log contains a gap")

                self._apply_event(db, event)
                offset = sequence

            db.execute(
                "UPDATE replication_progress SET last_offset=? WHERE id=1",
                (offset,),
            )

        return offset

    def _apply_event(self, db, event: dict[str, Any]) -> None:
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

        if version < state["version"]:
            return

        if version == state["version"]:
            if state["value"] != value or state["deleted"] != deleted:
                raise ValueError("Conflicting state for the same version")

            return

        if version != state["version"] + 1:
            raise ValueError("Record version contains a gap")

        payload = (
            None if deleted else json.dumps(value, ensure_ascii=False, allow_nan=False)
        )

        db.execute(
            """
            INSERT INTO records(table_name, record_key, value_json, version, deleted)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(table_name, record_key) DO UPDATE SET
                value_json=excluded.value_json,
                version=excluded.version,
                deleted=excluded.deleted
            """,
            (table, key, payload, version, int(deleted)),
        )


    def repair_state(self, table: str, key: str, state: dict[str, Any]) -> bool:
        version = state["version"]
        deleted = state["deleted"]
        value = state["value"]

        if type(version) is not int or version < 1:
            raise ValueError("Invalid repair version")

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

            if version < current["version"]:
                return False

            if version == current["version"]:
                if current["value"] != value or current["deleted"] != deleted:
                    raise ValueError("Conflicting state for the same version")

                return False

            payload = (
                None if deleted else json.dumps(value, ensure_ascii=False, allow_nan=False)
            )

            db.execute(
                """
                INSERT INTO records(table_name, record_key, value_json, version, deleted)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(table_name, record_key) DO UPDATE SET
                    value_json=excluded.value_json, version=excluded.version, deleted=excluded.deleted
                """,
                (table, key, payload, version, int(deleted)),
            )

        return True
