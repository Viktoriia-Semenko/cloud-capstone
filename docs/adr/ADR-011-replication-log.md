# ADR-011: Replication Log Structure and Ordering Guarantees

**Date:** 2026-12-01  
**Milestone:** 3 - Adding Durability with Replication

## Context

Milestone 3 requires a log structure that allows leaders to distribute record mutations to followers in the correct order.

Followers must be able to recover after a restart and continue synchronisation from their last applied offset.

The existing Milestone 2 implementation stores records in memory. A persistent mechanism is needed to support durable acknowledgements, record versions and recovery.

Wall-clock timestamps alone are not sufficient to guarantee the correct ordering of events in a distributed system.

## Decision

I will use **SQLite with a persistent append-only event log for each shard leader**.

Each replica will have its own SQLite database on persistent storage. The leader will expose a read-only internal endpoint that followers can use to retrieve events for replay.

### Event Structure

Each event will contain:

| Field | Purpose |
|---|---|
| Sequence number | Defines the order of events within a shard |
| Table name | Identifies the table containing the record |
| Record key | Identifies the record within the table |
| Mutation type | Identifies a create, update or delete operation |
| Value or tombstone | Contains the record data or marks a deletion |
| Record version | Identifies the version of the individual record |

### Ordering and Durability

The leader will assign a monotonically increasing sequence number to every event and maintain a version for each record.

The record mutation and corresponding log event will be committed in the same SQLite transaction before local durability is acknowledged.

Followers will apply events in sequence and store the resulting record state and applied offset in the same transaction. Stale record versions will be rejected, and deletion tombstones will be preserved to prevent old values from reappearing.

The event log will not be truncated during Milestone 3. Storage and durability settings will be verified before durable acknowledgements are claimed.

## Alternatives Considered

### In-Memory Event Log

An in-memory log would be simple and fast to implement.

However, the replication history would be lost when the leader restarts.

### Append-Only Text File

A text file could be used to store events in sequence.

However, additional mechanisms would be needed to ensure that record updates and log entries remain consistent after a crash.

### Amazon S3 or External Message Broker

These services could provide external event storage or delivery.

However, they introduce additional service dependencies, network requests and configuration within the AWS Academy environment.

## Consequences

**Positive:**

- Persistent event history supports incremental follower recovery.
- Sequence numbers provide deterministic ordering within each shard.
- SQLite transactions keep record mutations and log entries consistent.
- Record versions and tombstones support stale-version detection and read repair.
- No separate broker or external log service is needed for the initial implementation.

**Negative:**

- Persistent storage introduces disk I/O overhead.
- The event log and tombstones consume additional storage as mutations accumulate.
- A leader-local log remains vulnerable to loss of the underlying host or storage.
- Docker volumes alone do not protect data when the entire EC2 instance is replaced; cloud deployment and storage limitations must be addressed or documented.

## Validation

I will verify that:

1. CREATE, UPDATE and DELETE operations append the expected events in sequence.
2. Record versions increase correctly for repeated mutations of the same key.
3. Record changes and event entries are committed atomically.
4. The leader's records and log remain available after a restart with persistent storage retained.
5. Followers can request events after a specific sequence number.
6. Replayed events do not overwrite newer versions or resurrect deleted records.
7. The configured storage and transaction settings support the claimed durable acknowledgements.
