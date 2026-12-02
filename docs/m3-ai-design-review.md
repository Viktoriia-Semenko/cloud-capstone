# Milestone 3 — AI Architecture Design Review

Date: 2026-12-02

## Review context

The student asked to check whether anything remained before completing Milestone 3. This is the AI architecture critique produced in that review, based on the original project archive, the supplied implementation updates for Tasks 1–4 and 6 (excluding optional Task 5), and the student's reported local, CI and AWS benchmark results. It is not an independent audit of the final remote repository or the running AWS environment. The reconstructed implementation passed 58 Python tests during this review.

## AI response — architecture critique

The design is appropriate for demonstrating single-leader replication within the scope of Milestone 3. The strongest decisions are the atomic SQLite transaction for record and event creation, durable follower offsets, explicit quorum errors, and the separation of strict quorum reads from eventual reads. However, the following limitations deserve attention.

### 1. Replicas share one physical failure domain

**Severity: High for production durability.**

`infra/application.yaml` provisions one t3.small EC2 instance. `compose.aws.yaml` runs the coordinator and all six storage processes on it. Separate Docker volumes protect against container removal and process restart, but all remain dependent on the host and its storage. `deploy-cloudshell.sh --replace-app` explicitly destroys the application stack and its local databases.

Consequently, three logical replicas do not provide resilience against the loss of that EC2 instance or availability zone. The successful follower restart demonstration establishes process-level durability only.

Recommendation: keep the current architecture for the course demonstration, but distribute replicas across independent hosts and failure domains for a production system. Provide durable storage and a tested backup or restore strategy. Do not present the current deployment as multi-AZ high availability.

### 2. Coordinator restart can lose access to otherwise durable records

**Severity: High for availability and recovery.**

`coordinator/main.py` keeps the table catalogue, shard registration and hash ring in process memory. `register_table()` writes into the in-memory catalogue, while the record read and write handlers require the table to exist in that catalogue. `shard/main.py` registers a replica during application startup, not continuously. A coordinator-only restart can therefore lose table metadata and registered topology even though SQLite records and offsets remain intact.

`/ready` checks registration completeness rather than the live health of all replicas. After an already registered follower fails, it may still return HTTP 200.

Recommendation: persist table metadata, make registration renewable or add a recovery mechanism, and distinguish bootstrap readiness from live health and replication lag. Treat coordinator recovery as a separate failure mode rather than claiming that follower recovery solves it.

### 3. Write-quorum failure leaves the outcome uncertain

**Severity: High for correctness of client retries.**

`shard/main.py:write_mutation()` commits the local record and its event before calling `shard/write_quorum.py:wait_for_write_quorum()`. When the acknowledgement deadline expires, HTTP 503 is returned, but the mutation may still be durable on the leader and become visible on followers later. The Task 4 verification deliberately demonstrates this behaviour for W=3 when one follower is stopped.

This is a valid acknowledgement strategy for the scoped single-leader implementation, provided it is documented. It is not an atomic distributed commit or rollback protocol. The intersection rule R+W>N concerns successfully acknowledged writes under the assumed fixed membership and version ordering; it does not by itself establish linearizability or hide partially acknowledged writes.

Recommendation: document uncertain outcomes explicitly, avoid blind retries of CREATE, and consider idempotency keys and operation identifiers in a subsequent iteration. Do not introduce automatic rollback of an event that may already have been consumed by followers.

### 4. Replication lag and latency are not strictly bounded by polling

**Severity: Medium.**

`shard/replication.py` polls the leader every 0.25 seconds by default when caught up. Connection failures, backlog, SQLite contention and scheduling can delay replay. The configured interval is not a maximum staleness guarantee. `coordinator/quorum.py` also waits for a batch of read responses and attempts read repair before returning, which may increase tail latency. `shard/write_quorum.py` polls follower offsets for W>1 rather than receiving push acknowledgements.

Recommendation: measure lag in events and time, expose quorum timeouts and repair outcomes, and consider persistent client connections and more efficient acknowledgement handling only after profiling. Milestone 4 observability is a natural place to address these concerns.

### 5. Benchmark evidence is useful but not causal proof

**Severity: Medium.**

The final six workloads completed with zero failed measured operations. Workload A shows an increase in mean UPDATE latency from 114.16 ms to 251.71 ms to 327.75 ms as W rises. The observed throughput falls from 8.74 to 5.56 to 4.48 ops/sec. Workload B is less sensitive in overall throughput. These findings are consistent with the acknowledgement strategy.

However, M2 used in-memory storage and a different test date. The M3 configurations used different EC2 instances, and the remote MacBook client introduces network variability. The initial W2/R2 load stopped after an HTTP connection error; its server-side cause remains unknown. The successful repeat is used in the final comparison and the failed run is documented, not hidden.

Recommendation: keep the valid results and limitations. Multiple repetitions, controlled client placement and monitoring would provide stronger causal evidence. Do not claim that replication alone caused the observed improvement over M2.
