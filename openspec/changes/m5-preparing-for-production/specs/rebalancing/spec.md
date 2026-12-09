# Shard rebalancing

## ADDED Requirements

### Requirement: Staged consistent hash ring membership
The coordinator SHALL maintain persisted active and candidate ring generations and explicit pending, active and draining shard membership. New groups SHALL register idempotently and become eligible only when one leader and two followers are ready. Public CRUD SHALL continue routing via the active ring until verified cutover. Concurrent migrations SHALL NOT modify the ring independently. Table metadata and authoritative routing SHALL survive coordinator restart.

#### Scenario: Incomplete and complete group registration
- **WHEN** a new logical shard registers fewer than three ready replicas and later completes its replica set
- **THEN** it is initially pending, becomes eligible after readiness, and is not assigned public traffic before migration commits.

### Requirement: Background migration of changed-owner keys
The background migration SHALL scan stable bounded pages of source records including tombstones, compare each key's owner under the active and candidate rings, and transfer only changed-owner states. Imports SHALL preserve timestamp/origin metadata, be idempotent under LWW, append destination replication events and wait for durable replication before verification. The source SHALL remain authoritative for reads and writes during copying. Migration state and progress SHALL be observable.

#### Scenario: Adding a third shard
- **GIVEN** a populated two-shard ring
- **WHEN** a healthy third group is staged and migration runs
- **THEN** only keys whose calculated owner changes are copied, unchanged-owner keys stay in place, and existing reads still use the active ring.

#### Scenario: Repeated transfer
- **WHEN** an already copied record or tombstone is retried
- **THEN** destination logical state remains correct and a stale copy cannot overwrite a newer state.

### Requirement: Concurrent mutations and atomic cutover
Migration SHALL capture a source log watermark before copying and replay changed-owner events after that watermark. A final bounded write fence SHALL drain in-flight mutations, replay remaining changes and verify destination durability before atomically persisting/publishing the new ring generation. Reads SHALL remain on the old ring until cutover; subsequent requests SHALL use the new ring. Failed verification SHALL release the fence without publishing an unsafe ring. No acknowledged mutation SHALL be lost. Any write pause or retryable error SHALL be measured rather than claiming zero downtime without evidence.

#### Scenario: Concurrent update and delete
- **WHEN** a moving key is updated or deleted after its initial copy
- **THEN** ordered replay and the final fence capture the newest state, and the public API returns that state after cutover without resurrecting a deletion.

#### Scenario: Failed final verification
- **WHEN** a destination replica fails before cutover completes
- **THEN** the old ring remains authoritative, source data is retained and the write fence is safely released or recovered.

### Requirement: Migration recovery and scale-in
Migration SHALL persist sufficient progress to resume or roll back safely after interruption. Old copies SHALL NOT be removed before committed cutover and safe cleanup. A returning non-authoritative group with old data SHALL be reconciled or reset only after verifying ownership. Scale-in SHALL compute a candidate ring without the draining group, migrate its changed-owner records using the same protocol, and stop the group only after it no longer owns keys. At least the configured minimum active groups SHALL remain.

#### Scenario: Coordinator restart during copying
- **WHEN** the coordinator restarts before cutover
- **THEN** the persisted active ring remains authoritative and migration resumes or rolls back without losing acknowledged writes.

#### Scenario: Restart after cutover
- **WHEN** the coordinator restarts after the new ring is committed
- **THEN** the committed generation and table metadata are restored and stale source copies are not routed as authoritative.

#### Scenario: Removing a shard
- **WHEN** an eligible group is drained for scale-in
- **THEN** its owned live records and tombstones migrate to their new owners before it is stopped, and all acknowledged records remain accessible through the public API.

### Requirement: Distribution and correctness evidence
The dashboard SHALL report owned live keys per active logical shard, excluding tombstones, duplicate replicas and retained non-authoritative copies. The demo SHALL capture before/after counts, changed-owner keys, migrated keys, active ring generations and API verification results. Distribution SHOULD approach the shares expected from the consistent hash ring for a sufficiently large uniform workload; perfect balance SHALL NOT be assumed for arbitrary keys. Report observed imbalance and migration impact honestly.

#### Scenario: Before and after rebalancing
- **WHEN** the operator adds and subsequently removes a shard with a known workload
- **THEN** metrics and API checks demonstrate ownership changes, unchanged-key exclusion, data conservation accounting for concurrent mutations, and the observed distribution on remaining active groups.
