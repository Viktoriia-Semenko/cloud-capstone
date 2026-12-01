# Proposal: Milestone 3 - Adding Durability with Replication

## Why
Milestone 2 partitions keys between two logical shards, each with one in-memory storage process. Losing that process can lose its records. Milestone 3 will introduce replica sets, durable ordered replication and configurable consistency.

## What changes
1. Register three independent storage nodes per logical shard: one fixed leader and two followers. The hash ring continues to contain logical shard IDs, not replica IDs. Preserve the public CRUD contract and route writes to leaders.
2. Persist records and an append-only event log on the leader. Use ordered sequence numbers and per-key versions, including deletion tombstones. Followers will pull events from their persisted offsets and atomically persist applied state and offsets.
3. Implement configurable read and write acknowledgements, balanced replica selection, newest-version reads and read repair. Default N=3, W=1, R=3; test W=2 and W=3 as well. Explicitly document failure and retry semantics.
4. Demonstrate follower outage and incremental catch-up; benchmark the same YCSB workloads against the M2 baseline. Add optional Merkle-based anti-entropy only after the required work passes.
5. Update local and AWS deployment, verify persistence and the limits of the AWS Academy environment, and document tests, deployment, benchmarks and an AI architecture critique.

## Scope and constraints
- AWS Academy Cloud Architecting [187070], us-east-1; local Docker Compose for initial verification.
- Preserve existing FastAPI services, API, hash function and partitioning strategy.
- Fixed leaders; automatic leader election and multi-writer conflict resolution are out of scope for M3.
- A single EC2 host is acceptable for initial development only as process-level fault isolation. Host-level durability and redeployment storage must be assessed separately before the cloud demo.
- Existing M2 data is in memory. No live-data migration is promised by this change; use a disposable local dataset for verification.

## Acceptance
See `specs/replication/spec.md`. Implement in stages, committing this proposal and the ADRs before implementation. Unimplemented future stages remain open.
