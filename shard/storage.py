import json
import sqlite3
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
                    UNIQUE(table_name, record_key, version)
                );
            """
            )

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
                INSERT INTO events(table_name, record_key, operation, value_json, version)
                VALUES (?, ?, ?, ?, ?)
            """,
                (table, key, operation, payload, version),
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

    def read_events(self, after: int = 0, limit: int = 100) -> dict[str, Any]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM events WHERE sequence > ? ORDER BY sequence LIMIT ?",
                (after, limit),
            ).fetchall()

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

        return {
            "events": events,
            "next_offset": events[-1]["sequence"] if events else after,
        }
