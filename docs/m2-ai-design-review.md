# Milestone 2 — AI Architecture Design Review

**AI reviewer:** ChatGPT (GPT-6)  
**Project:** Cloud Capstone — Sharding the Load  
**Scope:** Coordinator, consistent hashing, Shards and AWS deployment

## Architecture Reviewed

The implemented system consists of:

- A FastAPI Coordinator exposing a REST JSON API.
- Two storage Shards using in-memory dictionaries.
- SHA-256 consistent hashing with 100 virtual nodes per Shard.
- Automatic Shard registration at startup.
- Docker Compose deployment on one AWS EC2 `t3.small` instance.
- GitHub Actions continuous integration.
- YCSB Workloads A and B for performance benchmarking.

The following critique was generated after implementation and functional verification.

---

## AI Critique 1 — Coordinator State Is Not Persistent

**AI critique**

The Coordinator stores table definitions, Shard registrations and its hash ring in process memory.

If the Coordinator restarts, this information is lost. Shards register during startup, but they do not continuously re-register when the Coordinator restarts independently.

This creates a risk that an otherwise running system loses its Shard registrations and begins operating in single-node mode. Subsequent requests could therefore access a different set of records.

**AI recommendation**

Introduce persistent Coordinator metadata and a registration recovery mechanism. Consider periodic Shard registration, health checks or registration reconciliation.

**Proposed student decision: ACCEPT**

The critique identifies a real limitation.

For Milestone 2, the application demonstrates Shard registration, consistent hashing and CRUD routing. Coordinator metadata persistence and recovery are not implemented.

I would document this behaviour rather than claim restart resilience. A future improvement would restore metadata and require Shards to re-register after Coordinator recovery.

**Relevant implementation:** `coordinator/main.py`, `shard/main.py`

---

## AI Critique 2 — Consistent Hashing Does Not Migrate Existing Records

**AI critique**

The consistent hashing implementation supports adding Shards to the ring.

However, adding a Shard changes the assignment of some keys without physically moving their existing records.

For example, a key originally stored on Shard 1 could be reassigned to Shard 2. The Coordinator would then read from Shard 2, where the record might not exist.

This means dynamic ring updates are not yet equivalent to safe, online rebalancing.

**AI recommendation**

Implement data migration when the Shard membership changes. During migration, retain a mechanism for serving records from their previous locations until the transfer is complete.

**Proposed student decision: ACCEPT AND DEFER**

This is a valid architectural limitation.

Milestone 2 focuses on routing records across registered Shards using consistent hashing. It does not implement migration of existing records following membership changes.

I would keep the initial Shard configuration stable during the current benchmark and document that online rebalancing is unsupported.

Data migration and safe Shard rebalancing are planned for Milestone 5.

**Relevant implementation:** `coordinator/hash_ring.py`, `coordinator/main.py`

---

## AI Critique 3 — Both Shards Share One EC2 Host

**AI critique**

The AWS deployment uses three Docker containers on one EC2 instance.

Although the Coordinator routes requests between separate storage processes, the Shards share the same physical host.

This configuration does not provide independent host-level failure isolation or demonstrate horizontal scaling across multiple machines.

A failure of the EC2 host makes the entire application unavailable.

**AI recommendation**

Deploy the Coordinator and Shards on separate EC2 instances to demonstrate physical distribution and independent failure domains.

**Proposed student decision: REJECT FOR MILESTONE 2**

I agree that separate EC2 instances would provide stronger infrastructure isolation.

However, I would not adopt this recommendation for the current milestone because the application runs inside an AWS Academy Sandbox with limited credits and deployment permissions.

Using one `t3.small` instance with three Docker containers reduces costs and operational complexity while still demonstrating logical sharding, hash-based routing and independent Shard processes.

This decision is documented in ADR-007.

I would not describe the current design as highly available or physically distributed. A multi-host deployment remains a possible future improvement.

**Relevant implementation:** `compose.aws.yaml`, `infra/application.yaml`, `ADR-007`

---

## Performance Evidence

The Milestone 2 YCSB baseline produced:

| Metric | Workload A | Workload B |
|---|---:|---:|
| Throughput (ops/sec) | 3.99 | 3.26 |
| READ p95 latency (ms) | 496.13 | 704.51 |
| READ p99 latency (ms) | 867.33 | 1047.55 |
| Failed measured operations | 0 | 0 |

Both workloads completed 1,000 measured operations successfully.

The benchmark client communicated with AWS over the public internet. Consequently, the results include network latency and cannot be used to isolate the performance cost of consistent hashing or individual Shards.

These results will serve as the baseline for subsequent milestones.

## Review Conclusion

The implementation demonstrates the essential Milestone 2 sharding functionality, but it is not production-ready.

The main limitations are:

1. Volatile Coordinator metadata.
2. Missing data migration when Shard membership changes.
3. Shared-host deployment without host-level fault isolation.

The proposed decisions are to accept the first limitation, accept and defer the second, and reject the multi-host deployment recommendation for the current milestone because of Sandbox constraints.

**Student decision status:** Proposed — to be confirmed before submission.

The design review distinguishes implemented features from planned improvements rather than claiming that the current system provides durability, high availability or automatic rebalancing.