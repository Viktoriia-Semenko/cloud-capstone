# ADR-012: Observability Metrics and Stack

**Date:** 2026-12-09
**Milestone:** 4

## Context

M3 exposes health and replication offsets but no historical metrics. M4 needs measurements that M5 can reuse.

## Decision

Use Prometheus histograms and counters in both FastAPI services, Grafana dashboards and Alertmanager. Keep a fixed expected inventory (including pending M5 targets as appropriate) so failed scrapes remain visible. Use 5-second scrape and evaluation intervals initially.

- Duration histogram in seconds, with buckets spanning 5 ms to 10 s and explicit 0.25, 0.5 and 1 s boundaries; compute p50/p95/p99 using histogram_quantile over summed bucket rates, not averages of per-node percentiles.
- Throughput: request counter rate; error rate: server errors / requests. Coordinator client CRUD is the primary service SLI; shard data paths are diagnostic SLIs, and replication/admin traffic is separated. Intentional client errors are reported separately from server errors.
- Health: scrape `up`, readiness and replica status. Distribution: live record counts per leader (not sums of all three replicas). Replication lag: missing event count and age of the oldest unapplied leader event; if status cannot be obtained, report unknown rather than zero.
- JSON logs with validated or generated request trace IDs propagated to shard HTTP calls, route, status and elapsed time; no keys, values or credentials. Background replication logs use separate correlation IDs. No full distributed span tracing is claimed.

Keep monitoring on the Compose network; publish only explicitly protected local/tunnel dashboard access.

## Alternatives Considered

CloudWatch is course-relevant but custom metric costs and Academy permissions need verification. Datadog/Sentry add external account dependencies. Prometheus/Grafana provide reproducible local and EC2 deployments.

## Consequences

Histogram percentiles are estimates. Scraping and counting records have overhead. Single-host monitoring cannot survive a host outage; high-cardinality labels and frequent full scans must be avoided.

## Validation

Generate known traffic, inspect counters and dashboard queries, correlate one CRUD trace across services, stop a follower and demonstrate alert firing and recovery.
