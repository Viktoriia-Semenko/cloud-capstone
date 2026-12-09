# ADR-017: Consistent Hash Ring Rebalancing

**Date:** 2026-12-09
**Milestone:** 5

## Context

M3 registers leaders directly in the active ring and uses fixed EXPECTED_SHARDS. Immediate ring mutation would misroute existing keys; data and tombstones are persistent on shard replicas.

## Decision

Use active and candidate ring generations with persisted membership and migration state. A complete new replica group registers as pending, not active. For each source, scan stable pages of records (including tombstones), compare owner under both rings and transfer only changed-owner records using idempotent timestamp-preserving imports. Append destination log entries and wait for durable replication before considering a transfer complete. Retain source as authoritative for all client reads/writes during copying; capture a source log watermark before copying, then replay changed-owner events after that watermark. Fence and drain writes briefly for final replay/verification, atomically publish the persisted new ring, and release the fence. Reads continue on the old ring until cutover. Serialize migrations; retry safely and keep the old ring active if verification fails. Resume or roll back incomplete work after restart. Keep old copies until cutover and safe cleanup; count only owned live keys for distribution. Scale-in reverses ownership before stopping the drained group. Do not claim zero downtime without measuring write interruptions.

Preserve stable table metadata and routing generation across coordinator restart. A target that rejoins with old data must be reconciled or reset only after proving it is not authoritative.

## Alternatives Considered

Immediate ring switch loses access to existing keys; global stop-the-world copy is simpler but disrupts reads; uncoordinated dual writes introduce partial success. Consistent hashing reduces moved keys compared with modulo rehashing.

## Consequences

Background migration consumes I/O and log space; final write fence adds latency or temporary retryable errors. A single coordinator remains a control-plane failure point. Correctness takes priority over fast scaling.

## Validation

Test add/remove, concurrent update/delete during copy, interrupted migration, restart recovery, unchanged-key exclusion, tombstone preservation and before/after owner counts; verify data through public API.
