# ADR-015: Timestamp Versioning and Last-Write-Wins

**Date:** 2026-12-09
**Milestone:** 4

## Context

M3 uses integer per-key versions and ordered offsets; equal-version divergence currently raises an error. M4 requires timestamp or vector-clock versions and explicit LWW.

## Decision

Extend each persisted record/event with an integer UTC timestamp (nanoseconds) and stable origin identifier. Compare (timestamp, origin) lexicographically in all read/repair/apply paths; for identical metadata with differing payload, reject corrupt duplicate identity explicitly rather than silently overwrite it. The leader allocates timestamps atomically as max(local wall time, previous key timestamp + 1). Preserve per-key counters for compatibility and event sequence for log ordering. Never equate event offset with a global timestamp. Keep tombstones in comparisons. Upgrade existing rows/events with deterministic synthetic timestamp order derived from their existing version and stable logical-shard origin, explicitly marked as legacy rather than historical event time. Imports during M5 preserve winning timestamps.

This is a single-writer timestamp-based LWW design, not a claim of globally accurate physical time, vector causality or multi-leader consensus.

## Alternatives Considered

Vector clocks with siblings preserve concurrency information but grow metadata and require merge policy; wall clock alone is vulnerable to regressions and ties; full HLC is an alternative with extra protocol complexity. M3 integer counters alone do not meet the explicit M4 versioning choice.

## Consequences

Clock skew can choose an unintended winner; LWW may discard a concurrent update. Timestamp order and replication sequence have different roles. Migration must preserve tombstones and timestamps.

## Validation

Test different timestamps, ties, backward clock, stale replay, deletion, read repair, and upgrade/restart of an M3 database.
