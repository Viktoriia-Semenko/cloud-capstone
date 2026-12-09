# Operations and final benchmark

## ADDED Requirements

### Requirement: Metrics- and alert-driven ops agent
A separate Python ops agent SHALL consume Prometheus metrics, Alertmanager alerts and topology summaries. It SHALL use a model-backed adviser for the preferred demonstration, with the provider isolated behind an interface; verify AWS Bedrock permissions in AWS Academy Cloud Architecting [187070] or use a local model if unavailable. The agent SHALL supply operational facts only, not stored user records or credentials. Proposals SHALL contain an allowlisted action (rebalance, scale_up, scale_down or no_action), observed evidence, reasoning and safety preconditions. A deterministic fallback MAY be used when a model is unavailable, but SHALL be identified as such, not claimed as a verified LLM integration.

#### Scenario: High p99 with available capacity
- **GIVEN** real high-latency metrics, a corresponding alert, healthy replication and capacity for another group
- **WHEN** the agent evaluates the operational context
- **THEN** it can propose scale_up with the observed p99, threshold, shard count and relevant preconditions as evidence.

#### Scenario: Uneven distribution
- **WHEN** metrics show significant ownership imbalance and a feasible ownership change is available
- **THEN** the agent can propose rebalance, explaining the observed imbalance and migration risks rather than claiming that more replicas alone fix it.

#### Scenario: Sustained low load
- **WHEN** eligible low-load metrics persist and safe scale-in is possible
- **THEN** the agent can propose scale_down with evidence and a precondition that ownership is drained before stopping any group.

#### Scenario: Missing metrics or unhealthy replication
- **WHEN** telemetry is missing, migration is active or replication is unhealthy
- **THEN** the agent does not recommend an unsafe executable action and explains the uncertainty or blocking condition.

#### Scenario: Model unavailable
- **WHEN** the configured LLM cannot be reached or permissions are denied
- **THEN** the service reports the model failure and explicitly labels any deterministic fallback output.

### Requirement: Restricted agent autonomy
The ops agent SHALL use read-only access to operational data. Model output SHALL be treated as untrusted and validated against the allowed action schema, observed facts, capacity bounds, health and migration status. The agent SHALL NOT directly invoke Docker, change topology, alter scaling policy or delete records. The deterministic autoscaling controller SHALL operate independently of agent recommendations. Human-approved execution is optional and SHALL require a separate approval gate, a specific proposal bound to the topology generation, revalidation and an audit trail if implemented.

#### Scenario: Invalid or unsafe model response
- **WHEN** the model proposes an unknown action, exceeds capacity bounds or provides invalid output
- **THEN** the proposal is rejected or converted to a safe no_action result; no infrastructure mutation occurs.

#### Scenario: Advisory-only operation
- **WHEN** the agent generates a valid scale-up, scale-down or rebalance proposal
- **THEN** the proposal is visible to the operator without giving the agent mutation credentials; any independent autoscaling action is attributable to the controller.

### Requirement: Health and deployed build identity
Coordinator and shards SHALL expose liveness and build-version endpoints. Existing health/readiness semantics SHALL be preserved and readiness SHALL distinguish a healthy active topology from incomplete groups. Version SHALL identify the deployed build (for example commit SHA or immutable build identifier), not a hard-coded API version; local unknown builds SHALL be labelled explicitly.

#### Scenario: Healthy and incomplete topology
- **WHEN** an operator queries coordinator and replica health/readiness endpoints during startup and after registration
- **THEN** liveness and readiness are distinguishable and an incomplete group is not advertised as active.

#### Scenario: Build verification
- **WHEN** the deployed coordinator and shard version endpoints are queried
- **THEN** their reported build identities can be checked against the deployed artifact or source revision.

### Requirement: YCSB performance evidence
YCSB SHALL run with autoscaling enabled under gradual load increase, sudden spike and sustained high load. Reports SHALL record time-aligned p50/p95/p99 latency, throughput, active logical shard and replica counts, errors, thresholds and scaling/migration events. Workload, operation counts, concurrency, quorum, host resources, build and environment SHALL be documented. Results SHALL be compared against the M2 baseline (and M3 where comparable), with differences in configuration and measurement boundaries explicitly discussed. No benchmark numbers SHALL be invented and missed scaling triggers SHALL be reported.

#### Scenario: Gradual load increase
- **WHEN** client load increases in documented stages
- **THEN** the timeline shows latency, throughput, active node counts and threshold decisions for each stage.

#### Scenario: Sudden spike
- **WHEN** load increases abruptly
- **THEN** the report captures transient tail latency, errors and whether the sustained trigger and cooldown permit scaling.

#### Scenario: Sustained high load and recovery
- **WHEN** load remains high long enough for eligible scaling and is then reduced
- **THEN** the report records provisioning, rebalancing, traffic on new nodes and eligible scale-in, or explicitly explains why a transition did not occur.

### Requirement: Reproducible delivery and defence evidence
M4 and M5 SHALL retain their separate proposals, ADRs and defence evidence. The README SHALL describe startup, verification, configuration, actual demo steps and limitations. CI SHALL test new behaviour without requiring live model credentials; live cloud, model and independent MCP client demonstrations SHALL be recorded separately. AI architecture critique and reasoned responses SHALL be prepared for each milestone.

#### Scenario: Repeatable verification
- **WHEN** a reviewer follows the documented startup and verification steps
- **THEN** they can reproduce local tests and identify the recorded cloud/demo evidence, model/provider limitations and benchmark configuration without assuming unavailable permissions.
