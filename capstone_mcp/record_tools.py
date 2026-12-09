import json
import os
import re
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
from pydantic import Field

OPERATIONS = frozenset({"EXISTS", "CREATE", "READ", "DELETE"})
READ_ONLY = frozenset({"EXISTS", "READ"})
SEGMENT_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"
Segment = Annotated[str, Field(min_length=1, max_length=128, pattern=SEGMENT_PATTERN, strict=True)]
MAX_VALUE_BYTES = 16 * 1024


class RecordToolError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)

    def result(self) -> dict[str, Any]:
        return {"ok": False, "error": {"code": self.code, "message": self.message}}


def valid_segment(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(SEGMENT_PATTERN, value) is not None


@dataclass(frozen=True)
class Policy:
    base_url: str
    tables: frozenset[str]
    scopes: frozenset[str] = READ_ONLY

    def __post_init__(self):
        parsed = urlsplit(self.base_url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ValueError("MCP coordinator must be a loopback HTTP origin")
        if not self.tables or any(not valid_segment(table) for table in self.tables):
            raise ValueError("MCP table allowlist must contain valid table names")
        if not self.scopes <= OPERATIONS:
            raise ValueError("Unknown MCP scope")
        if self.scopes & {"CREATE", "DELETE"} and any(
            not table.startswith("m4_mcp_") for table in self.tables
        ):
            raise ValueError("Write scopes require disposable m4_mcp_ tables")

    @classmethod
    def from_env(cls):
        return cls(
            os.getenv("CAPSTONE_MCP_URL", "http://127.0.0.1:8080"),
            frozenset(os.getenv("CAPSTONE_MCP_TABLES", "m4_mcp_demo").split(",")),
            frozenset(os.getenv("CAPSTONE_MCP_SCOPES", "EXISTS,READ").split(",")),
        )

    def check(self, operation: str, table: str, key: str):
        if not valid_segment(table) or not valid_segment(key):
            raise RecordToolError("invalid_input", "Invalid table or key; use a safe identifier of 1–128 characters")
        if operation not in self.scopes or table not in self.tables:
            raise RecordToolError("permission_denied", "Operation or table is not authorised")


class RecordTools:
    def __init__(self, policy: Policy, transport: httpx.AsyncBaseTransport | None = None):
        self.policy = policy
        self.transport = transport

    async def execute(self, operation: str, table: str, key: str, value: dict | None = None) -> dict:
        self.policy.check(operation, table, key)
        path = f"/tables/{table}/records"
        kwargs = {}
        if operation == "CREATE":
            try:
                if not isinstance(value, dict):
                    raise ValueError
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
                if len(encoded) > MAX_VALUE_BYTES:
                    raise ValueError
            except (TypeError, ValueError, UnicodeError, RecursionError):
                raise RecordToolError("invalid_input", "Value must be a JSON object of at most 16 KiB") from None
            method, expected = "POST", 201
            kwargs["json"] = {"key": key, "value": value}
        else:
            path += f"/{key}"
            method, expected = ("DELETE", 204) if operation == "DELETE" else ("GET", 200)
            if operation == "EXISTS":
                path += "/exists"
        try:
            async with httpx.AsyncClient(
                base_url=self.policy.base_url, timeout=10.0, follow_redirects=False,
                trust_env=False, transport=self.transport,
            ) as client:
                response = await client.request(method, path, **kwargs)
        except httpx.RequestError:
            raise RecordToolError("upstream_unavailable", "Coordinator request failed or timed out; mutation outcome may be unknown") from None
        if response.status_code != expected:
            errors = {
                404: ("not_found", "Record or table not found"),
                409: ("conflict", "Record already exists"),
                400: ("invalid_input", "Coordinator rejected input"),
                422: ("invalid_input", "Coordinator rejected input"),
                401: ("permission_denied", "Coordinator rejected access"),
                403: ("permission_denied", "Coordinator rejected access"),
            }
            code, message = errors.get(response.status_code, ("upstream_error", "Unexpected coordinator response; mutation outcome may be unknown"))
            raise RecordToolError(code, message)
        if operation == "DELETE":
            return {"ok": True, "table": table, "key": key, "deleted": True}
        try:
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError
            if operation == "EXISTS":
                if type(data.get("exists")) is not bool:
                    raise ValueError
                return {"ok": True, "table": table, "key": key, "exists": data["exists"]}
            if data.get("key") != key or not isinstance(data.get("value"), dict):
                raise ValueError
            return {"ok": True, "table": table, "record": {"key": key, "value": data["value"]}}
        except (ValueError, TypeError, RecursionError):
            raise RecordToolError("upstream_error", "Invalid coordinator response") from None
