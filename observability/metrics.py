import os
from contextlib import contextmanager
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Histogram, start_http_server

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
LABELS = ("service", "shard_id", "replica_id", "route", "method", "traffic", "status_class")
METHODS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}
COORDINATOR_DATA = {
    ("POST", "/tables/{table}/records"),
    ("GET", "/tables/{table}/records/{key}"),
    ("GET", "/tables/{table}/records/{key}/exists"),
    ("PUT", "/tables/{table}/records/{key}"),
    ("DELETE", "/tables/{table}/records/{key}"),
}
SHARD_DATA = {(method, "/internal" + path) for method, path in COORDINATOR_DATA} | {
    ("GET", "/internal/tables/{table}/records/{key}/state"),
}
MONITORING = {"/health", "/ready", "/metrics", "/version"}


class HttpMetrics:
    def __init__(self, service, shard_id="", replica_id=""):
        self.identity = (service, shard_id, replica_id)
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "capstone_http_requests_total", "Completed HTTP requests", LABELS,
            registry=self.registry,
        )
        self.errors = Counter(
            "capstone_http_server_errors_total", "HTTP requests ending in 5xx", LABELS,
            registry=self.registry,
        )
        self.duration = Histogram(
            "capstone_http_request_duration_seconds", "HTTP request duration in seconds",
            LABELS, buckets=BUCKETS, registry=self.registry,
        )
        self.sli_duration = Histogram(
            "capstone_sli_request_duration_seconds", "Eligible CRUD duration in seconds",
            ("service", "outcome"), buckets=BUCKETS, registry=self.registry,
        )
        for outcome in ("non_server_error", "server_error"):
            self.sli_duration.labels(service, outcome)

        data_routes = COORDINATOR_DATA if service == "coordinator" else SHARD_DATA
        for method, route in data_routes:
            for status_class in ("2xx", "4xx", "5xx"):
                labels = (*self.identity, route, method, "crud", status_class)
                self.requests.labels(*labels)
                self.duration.labels(*labels)
                if status_class == "5xx":
                    self.errors.labels(*labels)

    def observe(self, scope, status_code, elapsed):
        route = getattr(scope.get("route"), "path", None) or "unmatched"
        method = scope.get("method", "OTHER")
        method = method if method in METHODS else "OTHER"
        data_routes = COORDINATOR_DATA if self.identity[0] == "coordinator" else SHARD_DATA
        if route in MONITORING:
            traffic = "monitoring"
        elif (method, route) in data_routes:
            traffic = "crud"
        elif route.startswith("/internal/replication/") or route.endswith("/repair"):
            traffic = "replication"
        else:
            traffic = "admin" if route != "unmatched" else "other"
        status_class = f"{status_code // 100}xx" if 100 <= status_code < 600 else "other"
        labels = (*self.identity, route, method, traffic, status_class)
        self.requests.labels(*labels).inc()
        self.duration.labels(*labels).observe(elapsed)
        if status_class == "5xx":
            self.errors.labels(*labels).inc()
        if traffic == "crud" and (status_class in {"2xx", "5xx"} or status_code in {404, 409}):
            outcome = "server_error" if status_class == "5xx" else "non_server_error"
            self.sli_duration.labels(self.identity[0], outcome).observe(elapsed)

    @contextmanager
    def serve(self):
        port = os.getenv("METRICS_PORT")
        if not port:
            yield
            return
        server, thread = start_http_server(int(port), registry=self.registry)
        try:
            yield
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class MetricsMiddleware:
    
    def __init__(self, app, metrics):
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = perf_counter()
        status_code = 500
        started = False

        async def capture(message):
            nonlocal status_code, started
            if message["type"] == "http.response.start":
                status_code = message["status"]
                started = True
            await send(message)

        try:
            await self.app(scope, receive, capture)
        except Exception:
            if not started:
                status_code = 500
            raise
        finally:
            self.metrics.observe(scope, status_code, perf_counter() - start)
