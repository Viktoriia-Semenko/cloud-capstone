# ADR-009: Replication Factor and Quorum Values

**Date:** 2026-12-01  
**Milestone:** 3 - Adding Durability with Replication

## Context

Milestone 3 requires at least three replicas for each logical shard and quorum reads based on the rule `R + W > N`.

Our key-value store already uses consistent hashing to distribute records across two logical shards.

We need to choose the number of replicas and the number of acknowledgements required for reads and writes. These decisions affect data consistency, availability and response time.

## Decision

I will use **three replicas per logical shard (N = 3)**, with one fixed leader and two followers.

The default configuration will be `W = 1` and `R = 3`, following the single-leader approach described in the milestone requirements.

The quorum parameters will be configurable so that different configurations can be tested:

| N | W | R | Purpose |
|---|---|---|---|
| 3 | 1 | 3 | Default configuration with fast write acknowledgement |
| 3 | 2 | 2 | Balanced read and write quorum |
| 3 | 3 | 1 | Writes acknowledged by all replicas |
| 3 | 1 | 1 | Eventual consistency demonstration only |

The first three configurations satisfy `R + W > N`. The last configuration does not provide strict quorum guarantees and will only be used to demonstrate eventual consistency.

A write will be acknowledged after the required number of distinct replicas have durably stored it. A quorum read will return the newest record version, including deletion tombstones.

The Coordinator will distribute reads among eligible replicas when fewer than three are required. If R = 3, all three replicas must be queried.

If the requested quorum cannot be reached, the operation will return an error.

## Alternatives Considered

### Two Replicas

This would reduce resource usage but would not meet the minimum replication factor required by Milestone 3.

### Five Replicas

Five replicas could provide additional redundancy but would increase storage, communication and infrastructure costs.

### Leaderless Replication

Leaderless replication allows multiple replicas to accept writes.

However, it introduces concurrent write conflicts and more complex conflict resolution, which are not required at this stage.

## Consequences

**Positive:**

- Three replicas meet the milestone requirements.
- Configurable quorum values allow different consistency and performance trade-offs to be tested.
- W = 1 reduces the number of acknowledgements needed for writes.
- W = 2 and R = 2 can tolerate one unavailable follower while the leader remains available.
- Read load can be distributed across replicas when R is smaller than N.

**Negative:**

- W = 1 does not protect an acknowledged write against loss of leader storage before replication.
- R = 3 requires all replicas to respond successfully.
- W = 3 increases write latency and makes writes sensitive to follower failures.
- Replication requires additional storage and network communication.
- Quorum overlap alone does not guarantee full linearizability.
- A timed-out write may already have been applied, so retries need careful handling.

## Validation

I will verify that:

1. Each logical shard has three registered replicas.
2. The supported W and R configurations produce the expected quorum behaviour.
3. Reads select the newest version and do not return deleted records as live values.
4. Operations return an error when the required quorum cannot be reached.
5. Read requests are distributed across eligible replicas.
6. YCSB results for W = 1, W = 2 and W = 3 can be compared with the Milestone 2 baseline.
