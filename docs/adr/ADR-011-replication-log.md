# ADR-011: Log Structure and Ordering Guarantees

**Status:** Proposed

## Context
M3 requires ordered replication, durable acknowledgements, per-key versions and incremental replay. Wall-clock timestamps are not reliable for ordering concurrent events.

## Decision
Use a per-leader SQLite append-only event table on persistent storage, with a monotonically increasing sequence, table/key, mutation type, value or tombstone and per-key version. Commit the record mutation and event atomically before acknowledging local durability. Each follower will store its applied record state and offset atomically in its own SQLite database. Apply events in sequence, reject stale versions and preserve deletion tombstones. Do not truncate the log during M3. No external broker is required; expose a read-only internal log endpoint for replay. The storage and durability settings will be tested before claiming a durable acknowledgement.

## Alternatives and consequences
An in-memory log loses recovery history. A plain file requires careful crash-safe coordination between data and log; SQLite simplifies atomicity. S3 or a message broker adds network and service dependencies. A leader-local log has a host-failure risk unless storage and replica placement provide independent failure domains. Persistent volumes alone do not survive replacement of the entire EC2 host; cloud storage/deployment changes must address or disclose this limitation.
