# ADR-016: Scaling Metric and Thresholds

**Date:** 2026-12-09
**Milestone:** 5

## Context

M5 explicitly requires p99-based scaling. The current deployment uses one EC2 instance with six storage containers; adding a logical shard requires three new replicas and migration.

## Decision

Use coordinator client CRUD p99 from M4 over a rolling 1-minute window, with at least 20 observations. Initial scale-out: > 500 ms continuously for 30 seconds; scale-in: < 250 ms continuously for 5 minutes with sufficient samples. Cooldown: 2 minutes after a completed action; min/max active logical shards: 2/3 initially. Suppress actions during migration, missing metrics, unhealthy topology or failed capacity checks. CPU/memory are safety diagnostics, not triggers. Allow thresholds to be configured and record any benchmark overrides.

A restricted host-side Compose adapter will start/stop an allowlisted full replica group; no unrestricted Docker socket in the coordinator/agent. Scale-out is complete only when migration commits and the group serves traffic. Scale-in migrates first. Start with one host for Academy compatibility, verify resource headroom, and explicitly distinguish logical-shard scaling from EC2/ASG capacity scaling.

## Alternatives Considered

CPU scaling violates the requirement. Adding followers alone does not split key ownership. EC2 Auto Scaling Groups or Kubernetes operators offer broader capacity management but need verified permissions/storage/networking; defer until the logical migration mechanism is reliable.

## Consequences

More groups on one host may worsen contention and p99. Hot single keys may not benefit. Hysteresis, minimum sample count, cooldown and bounds limit thrashing but do not guarantee improvement.

## Validation

Drive real YCSB traffic above the configured threshold, observe new group readiness and ownership, then show safe scale-in after sustained low latency; report if the host saturates or a trigger does not fire.
