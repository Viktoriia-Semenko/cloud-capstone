# ADR-009: Replication Factor and Quorum Values

**Status:** Proposed

## Context
M3 requires three or more replicas per shard and R + W > N for quorum reads. The course's supplementary lecture also asks for configurable W/R and benchmarks with W=1, 2 and 3.

## Decision
Use N=3 with one fixed leader and two followers. Use W=1, R=3 by default, matching the single-leader example in the requirements. Allow W=2, R=2 and W=3, R=1 for experiments; these satisfy the strict overlap rule. Also allow an explicitly eventual R=1, W=1 demonstration. Count only distinct durable acknowledgements and select newest records by version (including tombstones). Balance reads among eligible replicas when R<N; R=N necessarily queries all replicas. Return an error when the requested quorum cannot be reached.

## Alternatives and consequences
N=2 does not meet the assignment; N=5 adds cost. Leaderless replication introduces multi-writer conflicts and is not required. W=1 lowers acknowledgement latency but can leave followers stale and cannot guarantee survival of leader storage loss before replication. R=3 requires every member to respond; W=2/R=2 tolerates one unavailable replica for quorum operations if the leader remains reachable. W=3 increases write latency and failure sensitivity. Quorum overlap alone does not imply full linearizability. A timed-out write may already have been applied; document retries rather than claim exactly-once semantics.
