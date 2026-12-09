# Proposal: Milestone 5 - Preparing for Production

## Why
The M3 topology is fixed: EXPECTED_SHARDS restricts registration and a leader is immediately added to the ring. The M4 metrics will provide a basis for workload-driven scaling, but stateful scaling requires replica-set provisioning, safe ownership changes and data movement rather than starting arbitrary replicas.

## What changes
1. Introduce explicit pending/active/draining logical shard membership, a persisted topology generation and a bounded rebalancing workflow. A new group must contain one leader and two followers before it is eligible for activation.
2. Add a resumable background migration that transfers only keys whose owner changes, including tombstones and timestamp metadata, while keeping the old owner authoritative until cutover. Support safe scale-in through the same process.
3. Configure a p99-driven scaling controller with hysteresis, minimum samples, cooldown, bounded capacity and failure guards. Start and stop complete shard groups through a restricted host-side Compose adapter; do not grant the application arbitrary Docker access. Verify actual new ownership and traffic.
4. Build an ops agent that reads metrics and alerts and proposes scale-up, scale-down or rebalance with evidence and reasons. It cannot mutate topology directly. A model-backed adviser is preferred, subject to verified Academy Bedrock access or a local model; a deterministic fallback is not evidence of a model-backed agent. Keep optional human-approved execution separate.
5. Add build version endpoints and preserve liveness/readiness distinction. Run YCSB gradual, spike and sustained load scenarios; record p99, throughput, active logical shard and replica counts over time and compare with M2. Document deployment, limitations and AI design review.

## Scope and constraints
- Depends on M4 observability and timestamp-based conflict resolution.
- Initially scale logical shard groups on the existing EC2/Compose host (also reproducible locally), not EC2 capacity. This does not create host/AZ fault isolation or guarantee higher throughput. Reassess cloud instance capacity, quotas and Academy permissions before benchmarking; no claim of EC2 Auto Scaling Group implementation.
- Keep public CRUD API and N=3. No leader election or multi-region consensus in this milestone.
- Proposed decisions in ADR-016 through ADR-018 must precede implementation. Optional approval-gated execution is not needed for the initial milestone.

## Acceptance
See `specs/scaling/spec.md`, `specs/rebalancing/spec.md`, `specs/operations/spec.md`. Actual cloud access, measurements and agent-client demonstrations are required separately.
