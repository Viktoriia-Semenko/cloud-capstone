# Autoscaling

## ADDED Requirements

### Requirement: Latency-driven scaling policy
The controller SHALL query M4 coordinator client CRUD p99 over a rolling 1-minute window with at least 20 observations. Initial scale-out SHALL require p99 above 500 ms continuously for 30 seconds. Scale-in SHALL require p99 below 250 ms continuously for 5 minutes with sufficient observations. CPU SHALL NOT trigger scaling; CPU and memory MAY be used for capacity safety checks. Thresholds and windows SHALL be configurable and benchmark overrides documented. Initial bounds SHALL be 2 to 3 active logical shards with a 2-minute cooldown after a completed action.

#### Scenario: Sustained high latency
- **GIVEN** two healthy active groups and available physical capacity
- **WHEN** eligible p99 exceeds the high threshold for the configured duration
- **THEN** the controller requests one additional logical shard group, not just another follower.

#### Scenario: Short spike or insufficient samples
- **WHEN** latency briefly breaches the threshold or fewer than the required observations are available
- **THEN** no scale-up is initiated from that evidence alone.

#### Scenario: Sustained recovery
- **GIVEN** three active healthy groups and no ongoing migration or cooldown
- **WHEN** eligible p99 remains below the low threshold for the configured duration
- **THEN** scale-in migrates ownership before stopping the drained group and never reduces the active count below two.

#### Scenario: Hysteresis
- **WHEN** p99 fluctuates between the low and high thresholds
- **THEN** the controller does not oscillate between adding and removing groups.

### Requirement: Scaling safety and lifecycle
Scaling SHALL use a restricted host-side Compose adapter to start or stop an allowlisted complete group (one leader and two followers). The coordinator and agent SHALL NOT have unrestricted Docker socket access. Actions SHALL be serialized and blocked during migration, cooldown, missing/stale telemetry, unsafe health or insufficient capacity. Missing samples SHALL reset sustained-threshold evidence rather than count as recovery. New groups SHALL not become active until readiness and migration succeed; scale-in SHALL not stop an authoritative group. Failures SHALL be observable and shall not cause uncontrolled retries. Logical-shard scaling on one EC2 host SHALL be distinguished from EC2 capacity scaling.

#### Scenario: Unavailable metrics or unhealthy cluster
- **WHEN** Prometheus is unavailable, sample freshness is unknown, or required replicas are unhealthy
- **THEN** the controller suppresses unsafe actions and records the reason rather than assuming low load.

#### Scenario: Bounds and cooldown
- **WHEN** a threshold is breached at the corresponding shard limit or during cooldown or migration
- **THEN** no overlapping or out-of-bounds action is started.

#### Scenario: Provisioning failure
- **WHEN** a new group fails readiness or migration verification
- **THEN** it remains inactive, authoritative routing is preserved, and the controller reports failure rather than a successful scale-out.

### Requirement: Workload-driven verification
A real load test SHALL demonstrate high-p99 triggering, provisioning a healthy group, migration, activation and traffic served by the new shard. A sustained low-latency test SHALL demonstrate eligible scale-in. The timeline SHALL record p99, shard/replica counts, action decisions, capacity constraints and errors. A test that never triggers a real action SHALL NOT be reported as successful autoscaling.

#### Scenario: Scale-out and scale-in under measured load
- **WHEN** YCSB generates sufficient sustained high load and subsequently eligible low load
- **THEN** recorded metrics and topology evidence show the requested and completed transitions, including traffic on the newly active shard and data availability after scale-in.
