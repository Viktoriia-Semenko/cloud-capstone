# Observability

## ADDED Requirements

### Requirement: HTTP metrics on coordinator and shards
The coordinator and every storage replica SHALL expose Prometheus counters for requests and server errors and a duration histogram in seconds. Labels SHALL be bounded (service, route template, method, status class and stable shard/replica identity); raw keys, values and trace IDs SHALL NOT be labels. Health checks and monitoring requests SHALL NOT enter the client CRUD SLIs; replication and administration SHALL be identifiable separately. Histograms SHALL use compatible buckets including 0.25, 0.5 and 1 seconds. p50, p95 and p99 SHALL be calculated from bucket rates, not by averaging instance percentiles. Throughput SHALL be a request rate and error rate SHALL be the fraction of eligible requests ending in server errors, with client errors separately visible.

#### Scenario: Successful and failed HTTP requests
- **GIVEN** the coordinator and replicas are instrumented
- **WHEN** a client performs successful CRUD, receives a semantic 404/409, and encounters an injected server failure
- **THEN** each eligible request increments its counter once and records duration, only server errors enter the server-error numerator, and coordinator and replica series are distinguishable.

#### Scenario: Bounded metric labels
- **WHEN** clients access many different record keys and unknown paths
- **THEN** metric labels use stable route templates or a bounded fallback and contain no record identifiers, payloads or credentials.

#### Scenario: No eligible traffic
- **WHEN** only health and metrics scrapes occur
- **THEN** the CRUD throughput does not increase and latency/error ratios without observations are reported as unknown rather than fabricated zeroes.

### Requirement: Structured request correlation
Both services SHALL produce JSON logs including timestamp, level, service, route, status, duration and a validated or generated trace ID. The coordinator SHALL propagate that ID in downstream HTTP requests. Background replication SHALL use separate correlation IDs where no client context exists. Logs SHALL NOT expose raw keys, values or credentials. This requirement provides correlation, not full span tracing.

#### Scenario: One request crosses services
- **WHEN** a CRUD request reaches one or more replicas
- **THEN** coordinator and relevant replica request logs share the same trace ID, and the ID is available in the response for investigation.

#### Scenario: Invalid incoming trace ID
- **WHEN** a caller sends a missing, oversized or invalid trace ID
- **THEN** the service generates a valid identifier and does not log the untrusted header verbatim.

### Requirement: Cluster health and replication telemetry
Prometheus SHALL track the expected inventory, including unavailable nodes, plus readiness, replica role, live record counts per logical shard and follower replication lag in events and seconds. Lag in seconds SHALL represent the age of the oldest unapplied leader event, not time since the last successful poll. Missing or stale status SHALL be distinguished from zero lag. Live record distribution SHALL count one authoritative copy per logical shard, excluding tombstones and duplicate follower copies; M5 SHALL extend this to owned keys during migration.

#### Scenario: Follower outage and recovery
- **GIVEN** a healthy replica set
- **WHEN** a follower stops, writes continue under an eligible quorum, and the follower restarts
- **THEN** its outage is visible, backlog is measurable or explicitly unknown, and lag returns to zero after catch-up while the expected inventory is preserved.

#### Scenario: Healthy idle follower
- **WHEN** the leader has no new mutations and its follower is caught up
- **THEN** lag remains zero rather than increasing simply because the workload is idle.

### Requirement: Dashboard and SLO reporting
Grafana SHALL present p50/p95/p99, throughput, server error rate, cluster health, replication lag and live records per logical shard, with coordinator and shard views. For default W=1/R=3, the initial 24-hour server-side objectives SHALL be 99% valid CRUD requests avoiding 5xx and 99% completing within 500 ms. The latency SLI SHALL use the 0.5-second bucket, not p99 directly. Observed sample counts and missing-data periods SHALL be reported; these objectives are not evidence of achieved availability.

#### Scenario: Known workload and SLI calculation
- **WHEN** test traffic includes fast, slow and failed requests
- **THEN** the dashboard displays rates and percentile estimates, and the SLI fractions agree with the corresponding eligible counter and histogram bucket increments.

### Requirement: Alerts and recovery
Prometheus SHALL evaluate rules and deliver firing/resolved events to Alertmanager. Initial thresholds from ADR-013 SHALL be: expected node down for 15 seconds; data-path p99 above 500 ms for 30 seconds with at least 20 observations in a rolling minute; oldest unapplied event age above 5 seconds for 15 seconds. Missing replication telemetry SHALL be independently detectable. Initial scrape and evaluation intervals SHALL be 5 seconds. Thresholds and detection times SHALL be documented, with actual timings recorded during tests. Metrics and dashboards SHALL remain private or accessed through protected local/tunnel access.

#### Scenario: Node-down alert
- **WHEN** an expected node is stopped for longer than the configured alert interval
- **THEN** its alert fires with identifying labels and resolves after the target recovers.

#### Scenario: High latency and low samples
- **WHEN** sustained eligible traffic breaches the p99 threshold with sufficient observations
- **THEN** a high-latency alert fires; a single slow request without sufficient observations does not trigger it.

#### Scenario: Lag and missing telemetry
- **WHEN** a follower accumulates lag above the threshold or its telemetry disappears
- **THEN** the corresponding lag or missing-telemetry alert fires; recovery resolves the relevant alert without treating missing samples as healthy.
