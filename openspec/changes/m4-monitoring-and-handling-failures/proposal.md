# Proposal: Milestone 4 - Monitoring and Handling Failures

## Why
The M3 store has two logical shards, each with a fixed leader and two SQLite-backed followers, an ordered replication log and configurable strict quorums. Health endpoints and offsets exist, but there is no operational metrics stack, end-to-end request correlation, timestamp-based conflict resolution or MCP interface.

## What changes
1. Instrument the coordinator and shard HTTP paths, collect latency distributions, throughput and errors, expose replica health, live record counts and replication lag; add correlated structured logs.
2. Deploy Prometheus, Grafana and Alertmanager; provision dashboards and rules for node down, high p99 and lag. Demonstrate detection and recovery.
3. Extend record states and replication events with durable timestamps and a deterministic LWW order. Preserve tombstones, ordered offsets and existing CRUD/quorum semantics. Exercise conflicting states, retries and upgrade of existing SQLite databases.
4. Expose EXISTS, CREATE, READ and DELETE through an MCP server with scoped authorisation and schemas; verify using an independent MCP client. Keep operational and registration endpoints outside the tool surface.
5. Update README, CI and cloud deployment as necessary; record actual demo evidence and an AI design critique with reasoned responses.

## Scope and constraints
- AWS Academy Cloud Architecting [187070], existing us-east-1 EC2/Docker Compose deployment; local Compose for reproducible tests. No personal AWS account or assumed IAM privileges.
- Retain N=3 and configurable W/R. Monitoring must not change acknowledgement semantics.
- Prefer private metrics and dashboards accessible via a trusted local session or tunnel; do not expose shard or admin endpoints to the public Internet.
- Optional incident automation, backups, retention and alternative merge strategy are deferred until required tasks pass.
- Proposed decisions are recorded in ADR-012 through ADR-015 before implementation. Thresholds are initial hypotheses, not measured SLO compliance.

## Acceptance
See `specs/observability/spec.md`, `specs/conflict-resolution/spec.md` and `specs/mcp/spec.md`. Each requirement needs working tests or recorded demo evidence; this proposal alone does not complete any implementation task.
