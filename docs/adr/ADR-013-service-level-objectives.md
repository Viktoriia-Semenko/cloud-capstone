# ADR-013: Service Level Objectives and Alert Thresholds

**Date:** 2026-12-09
**Milestone:** 4

## Context

M3 benchmark results are in docs/m3-ycsb-comparison.md. At W=1/R=3, reported Workload A read/update p99 are 188.29/148.86 ms; Workload B 168.06/209.41 ms. W=2/3 writes can exceed 500 ms. These are client-side measurements on one EC2 host, not server-side SLIs or evidence of availability.

## Decision

For the default W=1/R=3 deployment, propose these initial objectives over a 24-hour observed window: at least 99% of valid client CRUD requests avoid server-side 5xx, and at least 99% complete within 500 ms at the coordinator. Use a histogram bucket at 0.5 seconds for the latency SLI; p99 is a diagnostic percentile. Report request counts and unknown/no-traffic windows. A valid 404/409 is a semantic result, not a server error. Client-side network outages are outside these server-side SLIs and must be reported separately.

Initial alerts: expected scrape target down for 15 seconds; coordinator or shard data-path p99 > 500 ms for 30 seconds with at least 20 observations in the rolling 1-minute window; oldest unapplied replication event age > 5 seconds for 15 seconds. Missing replication telemetry is an independent fault, not proof of low lag. Detection is approximate and depends on scrape/evaluation intervals and timeouts. Measure actual detection time.

These thresholds are hypotheses for the default configuration and will be calibrated using new M4 server-side data; report other quorum configurations separately.

## Alternatives Considered

Use M3 client p99 directly as a service SLO (rejected: different measurement boundary); alert on every slow request (rejected: noisy); adopt 99.99% uptime (rejected: not justified on one host).

## Consequences

The proposed objectives are not production guarantees. Low sample counts and missing telemetry can mask latency alerts; report those explicitly. Availability during whole-host loss is not independently monitored.

## Validation

Check rule syntax and evaluate normal, high-latency, no-traffic and node-down cases; record observed SLI and alert timings.
