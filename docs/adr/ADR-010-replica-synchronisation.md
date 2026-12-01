# ADR-010: Replica Synchronisation Mechanism

**Status:** Proposed

## Context
Each logical shard needs independent replicas, load distribution and restart recovery without reading the whole log.

## Decision
Keep one fixed leader and two followers per shard. Each replica has an independent process, stable replica ID and URL. Register membership separately from key ownership; only logical shards enter the hash ring. Leaders accept mutations, followers reject direct writes. Followers will pull ordered batches from the leader by last applied sequence and store their state and offset in a single durable transaction. For W>1 the leader will wait for enough durable follower acknowledgements; catch-up continues asynchronously. Reads will use record versions and repair stale values without regressing versions or advancing offsets past unapplied events.

## Alternatives and consequences
Kafka/RabbitMQ can decouple services but add broker operation and complexity. A shared database would not demonstrate independent replicas. Pull-based replay avoids a separate broker, but adds polling delay and depends on leader log availability. Fixed leadership is deliberately simpler than Raft; leader failure makes writes unavailable. The initial Compose deployment demonstrates process isolation, not protection from total host loss.
