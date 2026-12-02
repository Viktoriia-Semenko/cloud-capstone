# ADR-010: Replica Synchronisation Mechanism

**Date:** 2026-12-01  
**Milestone:** 3 - Adding Durability with Replication

## Context

Milestone 3 requires each shard to have multiple replicas that store copies of the same records.

Followers must receive updates from the leader, participate in read operations and recover after a restart without replaying the entire event log.

We need a synchronisation mechanism that can be implemented using our existing Python, FastAPI and Docker Compose architecture.

## Decision

I will use **single-leader replication with offset-based log replay**.

Each logical shard will contain one fixed leader and two followers. Every replica will have an independent process, a unique replica ID and its own URL.

The Coordinator will register replica membership separately from shard ownership. Only logical shards will be added to the consistent hashing ring.

### Write and Synchronisation Process

1. The leader will receive client write requests and record mutations in an ordered event log.
2. Each follower will request batches of events from the leader using its last applied sequence number (offset).
3. The follower will apply events in order and persist its record state and offset in the same durable transaction.
4. After a restart, the follower will request only the events that it has not applied yet.
5. For W greater than 1, the leader will wait for the required number of durable follower acknowledgements before acknowledging the write.

Followers will reject direct client write requests. Synchronisation and catch-up will continue asynchronously.

### Read Repair

The Coordinator will use record versions to identify stale replicas during reads and repair outdated values where necessary.

Read repair must not replace a newer record with an older version or advance a follower's offset past events it has not applied.

## Alternatives Considered

### Message Broker (Kafka or RabbitMQ)

A message broker could decouple the leader and followers and support event delivery.

However, it would introduce additional infrastructure and operational complexity for the current project.

### Shared Database

All replicas could use a single shared database.

However, this would not demonstrate independent replica storage and recovery.

### Automatic Leader Election

A consensus algorithm such as Raft could be used to elect a new leader when the current leader fails.

However, automatic leader election is not required for the selected Milestone 3 design and would introduce additional complexity.

## Consequences

**Positive:**

- One leader controls the order of write operations within each shard.
- Followers can recover by replaying only missing events.
- Independent replica storage supports recovery after process restarts.
- Followers can participate in read operations and help distribute the read load.
- No separate message broker is required.

**Negative:**

- Asynchronous synchronisation can introduce replication lag.
- Polling creates additional communication between the leader and followers.
- Followers depend on the leader's event log for catch-up.
- Writes become unavailable when the fixed leader fails.
- Containers on a single EC2 host do not provide protection against loss of the entire host.

## Validation

I will verify that:

1. Two logical shards register six replicas with the Coordinator without changing the number of hash positions.
2. Followers reject direct client write requests.
3. Follower records converge to the leader's records after writes.
4. A stopped follower can restart and replay only missing events using its stored offset.
5. Follower state and offset survive a restart when persistent storage is retained.
6. Reads with different R values behave as expected while a follower is catching up.
7. Read repair does not overwrite newer versions or skip unapplied events.
