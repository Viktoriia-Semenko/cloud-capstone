# Conflict resolution

## ADDED Requirements

### Requirement: Durable timestamp-based versions
Each committed record state and replication event SHALL retain a UTC nanosecond timestamp and stable origin identifier in addition to its existing per-key integer version and log sequence. The leader SHALL allocate a timestamp atomically as max(local wall-clock time, previous key timestamp + 1). Origin identity SHALL be stable across restarts. Version order SHALL be independent of replication offsets. Record, event and version changes SHALL be persisted consistently.

#### Scenario: Consecutive writes and backward clock
- **GIVEN** a record with a committed timestamp
- **WHEN** the next mutation occurs at the same wall-clock time or after the clock moves backwards
- **THEN** its timestamp is strictly greater than the previous timestamp and survives restart.

#### Scenario: Upgrade from M3
- **GIVEN** a populated M3 SQLite database with integer versions and replication offsets
- **WHEN** the upgraded service starts and subsequently restarts
- **THEN** legacy records and events receive deterministic synthetic timestamp ordering derived from existing versions and stable logical-shard origins, without claiming historical wall-clock accuracy or resetting offsets.

### Requirement: Deterministic last-write-wins
Read selection, read repair, replication apply and M5 imports SHALL use the same lexicographic comparison of (timestamp, origin). An older state SHALL NOT replace a newer state. Identical versions and identical contents SHALL be idempotent. Identical version metadata with different contents SHALL be rejected as corruption, not silently resolved. LWW does not establish causal order or eliminate clock skew between origins.

#### Scenario: Different timestamps
- **WHEN** a quorum read encounters two valid states with different timestamps
- **THEN** the highest timestamp wins and repair brings stale replicas towards that state while preserving replication progress.

#### Scenario: Equal timestamps from different origins
- **WHEN** two valid states share a timestamp but have different origin identifiers
- **THEN** all replicas select the same lexicographically greater origin regardless of arrival order.

#### Scenario: Duplicate and corrupt replay
- **WHEN** an identical event is replayed or a conflicting payload arrives with identical version metadata
- **THEN** the identical replay has no additional state effect and the conflicting identity is explicitly rejected.

### Requirement: Tombstones and ordered replication
Deletes SHALL persist a versioned tombstone and participate in the same comparison as live records. Delayed writes SHALL NOT resurrect newer deletions. A newer legitimate create may supersede a tombstone under existing API semantics. Followers SHALL continue to apply ordered log events and persist offsets atomically; a stale but valid event SHALL NOT overwrite newer state. M3 quorum acknowledgement semantics SHALL remain unchanged.

#### Scenario: Tombstone and delayed event
- **WHEN** a newer deletion is followed by an older replay or repair
- **THEN** the deleted state remains the winner and public reads/exists reflect deletion.

#### Scenario: Follower catches up after interruption
- **WHEN** a follower restarts behind the leader after a series of updates and deletes
- **THEN** it resumes from its persisted offset, converges under LWW and preserves the newest state including tombstones.
