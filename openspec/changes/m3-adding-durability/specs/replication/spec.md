# Replication

## ADDED Requirements

### Requirement: Replica-set membership
The system SHALL register at least three independent storage nodes for each logical shard; the initial configuration SHALL use one fixed leader and two followers. Each node SHALL have a stable replica ID, role and internal URL. Duplicate registration with identical metadata SHALL be idempotent. Conflicting registration SHALL be rejected. Only the logical shard SHALL be added to the existing consistent hash ring; public CRUD SHALL route to the leader until quorum reads are introduced. Followers SHALL reject direct client mutations.

#### Scenario: Two replica sets start
- **WHEN** the two configured shard groups register their three nodes
- **THEN** the coordinator exposes six registered replicas across two logical shards and retains 200 virtual hash positions
- **AND** CRUD continues to work through the existing public API.

#### Scenario: Partial registration
- **WHEN** a configured group has not fully registered
- **THEN** initial cluster readiness SHALL return HTTP 503 and distributed CRUD SHALL NOT silently fall back to local storage or remap keys to an incomplete ring.

### Requirement: Durable replication log
The leader SHALL durably record ordered mutations, including deletion, in an append-only log. Each mutation SHALL carry a monotonically increasing sequence and a per-key version. Followers SHALL consume the log, persist their own state and offset atomically, reject stale versions and resume after the last applied offset on restart.

#### Scenario: Follower recovery
- **WHEN** a follower is stopped, writes occur and it restarts
- **THEN** it replays only the unapplied range and converges to the leader's state.

### Requirement: Configurable quorum operations
The system SHALL support N=3 and configurable W/R in the range 1..3; strict quorum configurations SHALL satisfy R+W>N. The default SHALL be W=1, R=3. Writes SHALL acknowledge only after W distinct replicas durably acknowledge; reads SHALL query R distinct replicas, return the newest version, and repair stale replicas. Insufficient acknowledgements SHALL NOT be reported as success. R=1 with W=1 MAY be used as an explicitly eventual-consistency demonstration, not a strict quorum. Replica selection SHALL be balanced where the chosen R permits it.

#### Scenario: Quorum and stale follower
- **WHEN** a follower is unavailable during a write and returns
- **THEN** the system demonstrates the difference between an eventual single-replica read and a strict quorum read and shows repair or replay convergence.

### Requirement: Performance comparison
The system SHALL benchmark M3 using YCSB workloads comparable to M2, report throughput and tail latency (including p99) for W=1, W=2 and W=3, and document environmental differences and observed trade-offs.
