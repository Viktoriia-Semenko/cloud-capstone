import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

import httpx
from starlette.responses import PlainTextResponse

TRACE_HEADER = "X-Trace-ID"
TRACE_HEADER_BYTES = b"x-trace-id"
TRACE_PATTERN = re.compile(rb"[0-9a-f]{32}")
trace_id_var = ContextVar("capstone_trace_id", default=None)
logger = logging.getLogger("capstone.structured")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)

logging.getLogger("httpx").setLevel(logging.WARNING)


def new_trace_id():
    return uuid4().hex


def incoming_trace_id(headers):
    values = [value for name, value in headers if name.lower() == TRACE_HEADER_BYTES]
    if len(values) == 1 and TRACE_PATTERN.fullmatch(values[0]) and values[0] != b"0" * 32:
        return values[0].decode("ascii")
    return new_trace_id()


@contextmanager
def trace_scope(trace_id=None):
    trace_id = trace_id or new_trace_id()
    token = trace_id_var.set(trace_id)
    try:
        yield trace_id
    finally:
        trace_id_var.reset(token)


def log_event(event, service, *, level=logging.INFO, **fields):
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": logging.getLevelName(level),
        "event": event,
        "service": service,
        "trace_id": trace_id_var.get() or new_trace_id(),
        **fields,
    }
    logger.log(level, json.dumps(entry, separators=(",", ":")))


async def attach_trace_id(request):
    request.headers[TRACE_HEADER] = trace_id_var.get() or new_trace_id()


def traced_client(**kwargs):
    return httpx.AsyncClient(event_hooks={"request": [attach_trace_id]}, **kwargs)


class TraceMiddleware:
    def __init__(self, app, service, shard_id="", replica_id=""):
        self.app = app
        self.identity = {"service": service, "shard_id": shard_id, "replica_id": replica_id}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = perf_counter()
        status = 500
        started = False
        error_type = None
        with trace_scope(incoming_trace_id(scope.get("headers", []))) as trace_id:
            async def respond(message):
                nonlocal status, started
                if message["type"] == "http.response.start":
                    status = message["status"]
                    started = True
                    headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != TRACE_HEADER_BYTES]
                    message = {**message, "headers": headers + [(TRACE_HEADER_BYTES, trace_id.encode("ascii"))]}
                await send(message)

            try:
                await self.app(scope, receive, respond)
            except Exception as exc:
                error_type = type(exc).__name__
                if started:
                    raise
                await PlainTextResponse("Internal Server Error", status_code=500)(scope, receive, respond)
            finally:
                route = getattr(scope.get("route"), "path", None) or "unmatched"
                method = scope.get("method", "OTHER")
                if method not in {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}:
                    method = "OTHER"
                level = logging.ERROR if status >= 500 or error_type else logging.WARNING if status >= 400 else logging.INFO
                log_event("http_request", **self.identity, level=level, route=route,
                          method=method, status=status, duration_ms=round((perf_counter() - start) * 1000, 3),
                          **({"error_type": error_type} if error_type else {}))
