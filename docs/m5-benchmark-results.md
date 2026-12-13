# Milestone 5 — AWS benchmark and operational verification

**Date:** 10 December 2026
**Deployment revision:** `292489868ac8264a3fe7686c7d1379c86a6abb21`

## 1. Experimental environment

- AWS Academy, Amazon Linux 2023, EC2 `t3.medium`, Docker Compose, a single physical host.
- Two to three logical shards, each with a leader and two followers; one coordinator. SQLite persistent storage, ordered replication log, consistent hashing.
- Quorum: N=3, W=1, R=3. A normal write requires the leader's durable acknowledgement; reads query three replicas.
- YCSB 0.17.0, custom REST binding on a MacBook Air; remote HTTP includes network latency. Prometheus/Grafana/Alertmanager run on EC2; monitoring access is via SSH forwarding.
- Fixed baseline: 1,000 loaded records and 1,000 measured operations per workload, one thread, unlimited target throughput; autoscaler stopped.
- Dynamic benchmark: Workload A (50% reads, 50% updates), reusing its loaded 1,000-record table. Other test tables remained in the cluster, so rebalancing covered the entire logical store, not only the active YCSB table.

The deterministic autoscaler uses the coordinator's CRUD p99 over a rolling one-minute window, not CPU. Production defaults are 500 ms/30 s for scale-up, 250 ms/300 s for scale-down, and 120 s cooldown. The demonstration used 180 ms/15 s, 150 ms/30 s and 20 s cooldown, with at least 20 estimated observations, a five-second polling interval and two to three logical shards. Healthy, fresh telemetry and applicable migration/capacity checks are required. The demonstration thresholds are not claimed to be validated production settings.

## 2. Fixed-topology YCSB results

Smoke test: both workloads loaded 30 records and completed 20 measured operations each without failures. Throughput was 7.52 ops/s (A) and 8.34 ops/s (B).

The historical M2 and M3 figures below are taken from [M2 baseline](m2-ycsb-baseline.md) and [M3 comparison](m3-ycsb-comparison.md). M3 W1/R3 is the matching quorum configuration; both earlier milestones used `t3.small`. Latencies are expressed in milliseconds (YCSB output is in microseconds).

### Workload A — 50% reads / 50% updates

| Metric | M2 | M3 W1/R3 | M5 W1/R3 |
|---|---:|---:|---:|
| Throughput (ops/s) | 3.99 | 8.74 | 9.26 |
| Runtime (s) | 250.60 | 114.40 | 108.03 |
| READ successful operations | 506 | 486 | 505 |
| READ mean (ms) | 254.90 | 114.11 | 107.67 |
| READ p95 (ms) | 496.13 | 131.20 | 122.18 |
| READ p99 (ms) | 867.33 | 188.29 | 136.45 |
| UPDATE successful operations | 494 | 514 | 495 |
| UPDATE mean (ms) | 245.71 | 114.16 | 107.94 |
| UPDATE p95 (ms) | 469.50 | 127.62 | 116.74 |
| UPDATE p99 (ms) | 864.26 | 148.86 | 131.71 |
| Failed measured operations | 0 | 0 | 0 |

### Workload B — 95% reads / 5% updates

| Metric | M2 | M3 W1/R3 | M5 W1/R3 |
|---|---:|---:|---:|
| Throughput (ops/s) | 3.26 | 8.76 | 9.21 |
| Runtime (s) | 306.69 | 114.15 | 108.55 |
| READ successful operations | 957 | 956 | 948 |
| READ mean (ms) | 306.75 | 113.82 | 108.29 |
| READ p95 (ms) | 704.51 | 128.70 | 124.03 |
| READ p99 (ms) | 1047.55 | 168.06 | 141.95 |
| UPDATE successful operations | 43 | 44 | 52 |
| UPDATE mean (ms) | 300.15 | 115.53 | 108.28 |
| UPDATE p95 (ms) | 829.95 | 127.36 | 115.90 |
| UPDATE p99 (ms) | 905.73 | 209.41 | 117.63 |
| Failed measured operations | 0 | 0 | 0 |

![Historical baseline comparison](figures/m5-baseline-comparison.svg)

Relative to the reported M2 baseline, M5 throughput increased by approximately 132.0% (A) and 182.6% (B), while READ p99 decreased by 84.3% and 86.4%, respectively. Compared with M3 W1/R3, throughput increased by approximately 5.9% and 5.2%. These are observed differences, not causal estimates: M2 used in-memory storage, M3/M5 use SQLite and replication, M5 used a different instance type, and the experiments were conducted on different dates. The baseline was run with fixed topology, so it cannot establish an autoscaling speed-up. Single runs, network variability, CPU credits and small UPDATE sample counts (especially B) limit inference.

## 3. AWS operational autoscaling demonstration (read workload, not YCSB)

Before the dynamic YCSB test, a separate controlled `ops.workload` experiment demonstrated the complete automatic cycle 2 → 3 → 2 logical shards (generations 1 → 2 → 3). All replicas remained on the same EC2 host.

| Metric | Scale-up | Scale-down |
|---|---:|---:|
| p99 at decision (ms) | 937.41 | 78.87 |
| Sustained threshold window observed (s) | 15.81 | 30.28 |
| Decision to action completed (s) | 28.56 | 3.51 |
| Migration-start to action completed (s) | 17.81 | 3.41 |
| Active logical shards | 2 → 3 | 3 → 2 |
| Committed generation | 2 | 3 |

| Client workload | High load | Reduced load |
|---|---:|---:|
| Threads | 16 | 1 |
| Configured duration (s) | 300 | 240 |
| HTTP 200 | 12450 | 737 |
| Successes / configured duration (req/s) | 41.50 | 3.07 |
| Reads served by shard-1 | 5359 | 334 |
| Reads served by shard-2 | 3377 | 312 |
| Reads served by shard-3 | 3714 | 91 |

Shard 3 served real traffic before scale-in. The final 91 reads during reduced load occurred while the third shard was still active. After scale-out, 80 logical live records were distributed 26/25/29; after scale-in, 32/48 (80 total). The first observed pre-scale-out distribution was 13/27 (40 total), before the second test table appeared in the metrics; the exact pre-scale-out 80-record split was not directly captured in the provided log.

![Observed controller telemetry during read-only autoscaling demonstration](figures/m5-read-autoscaling.svg)

The chart uses actual evaluation events from the saved terminal transcript. The middle series is an approximate rolling CRUD request rate derived from Prometheus `increase(...[1m])/60`, not client-measured throughput. The node count is expected logical membership (one coordinator plus three replicas per active shard), not an independent scrape-health measurement. Missing p99 observations are left as gaps. Monitoring screenshots separately confirmed 10/10 active targets after scale-out. HighLatency fired during heavy traffic and resolved when latency fell. A controlled follower stop/restart also demonstrated failure detection and recovery to 7/7 targets; this does not establish tolerance of a physical EC2 failure.

## 4. YCSB gradual load increase (autoscaler enabled)

Run: `benchmark/results/20261210T113359Z_m5_gradual/`. Start: 11:34:02 UTC; final phase ended at approximately 11:44:09 UTC. Each phase ran as a separate YCSB process against the same Workload A table. Targets are offered rates, not guaranteed achieved rates.

| Phase | Threads | Target (ops/s) | Requested time (s) | Actual phase time (s) | Throughput (ops/s) | READ p99 (ms) | UPDATE p99 (ms) | READ OK | UPDATE OK |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Low | 1 | 3 | 90 | 91.63 | 2.99 | 129.02 | 138.75 | 140 | 130 |
| Medium | 8 | 30 | 90 | 91.73 | 29.87 | 561.66 | 569.86 | 1348 | 1348 |
| High | 32 | Unlimited | 180 | 181.88 | 46.93 | 1064.96 | 969.73 | 4192 | 4270 |
| Recovery | 1 | 3 | 240 | 241.72 | 3.00 | 137.86 | 148.86 | 350 | 370 |

All four processes exited with code 0. The provided READ/UPDATE return-code summaries contain 12,148 successful operations and no reported non-OK return codes. The full raw YCSB outputs should be retained for verification. Phase wall-clock time includes process overhead and may differ from YCSB's measured runtime.

![Gradual profile phase results](figures/m5-gradual-profile.svg)

Throughput increased approximately 15.7-fold between low and high phases, but tail latency increased substantially. Recovery returned client-observed latency to approximately the low-load level. YCSB p99 is end-to-end client latency and is distinct from coordinator-side Prometheus p99 used by the autoscaler.

### Topology and migration outcome

| Observation | Generation | Active shards | Migration |
|---|---:|---:|---|
| Start | 3 | 2 | Previously committed |
| At profile end | 3 | 2 | Copying, replay phase; candidate generation 4 |
| Subsequent topology query | 4 | 3 | Committed, verified |
| Subsequent idle controller evaluation | 4 | 3 | Committed; zero samples, no scaling action |

| Migration metric | At profile end | After commit |
|---|---:|---:|
| Records scanned | 2140 | 2140 |
| Copy transfers | 633 | 633 |
| Replay events | 4107 | 5487 |
| Replay transfers | 1299 | 1800 |
| Verified keys | Not yet reported | 633 |
| Write-fence time before commit (ms) | Not yet reported | 69225.73 |

Final replay offsets matched the recorded targets: shard-1 4107, shard-2 4711. Final logical key distribution was 745 / 762 / 633 (2,140 live records). The copied keys represented 29.58% of the scanned records; replay transfers are additional events and must not be counted as distinct moved keys. The old ring remained active at the end of the YCSB profile, and the new ring was activated only after migration verification. This is evidence of a successful delayed scale-out, not of improved high-load performance on the new shard during the measured profile.

The write-heavy workload accumulated a large replay backlog. The recorded pre-commit write-fence interval of 69.23 seconds is a material production limitation. Because the commit occurred after the measured phases, the zero reported YCSB errors cannot prove uninterrupted writes during final cutover. The metric is a measured fence interval, not a directly measured client outage. A future improvement would be to reduce verification work under the fence, improve replay batching and set a bounded cutover budget with safe abort/retry.

After traffic stopped, the controller correctly declined to scale down: p99 was null and the sample count was zero. Low request volume or missing samples is not evidence of low latency. No further recovery workload was run; the final observed topology remained generation 4 with three active shards. The earlier read-only demonstration independently proved automatic scale-in.

## 5. AI Ops Agent verification with AWS telemetry

Ollama `qwen2.5:0.5b` ran on the MacBook, consuming the AWS coordinator, Prometheus and Alertmanager data through SSH forwarding. The observed generation was 3, with two active shards, p99 208.50 ms, approximately 814.91 estimated observations, healthy/fresh telemetry and no firing alerts. With an operator capacity confirmation, 180 ms scale-up threshold and 15 s sustained window, the deterministic policy reported `scale_up`; the validated LLM proposal also recommended `scale_up`. Output recorded `source=ollama`, `model_error=null`, `advisory_only=true` and mandatory capacity/health/replay rechecks. The model was not given a migration token and no scaling action was executed by it.

The proposal's reasoning referred to health and the sustained policy decision, but did not cite the actual numeric p99 in its evidence list. Schema validation and agreement with policy do not prove full factual correctness. Human-approved execution is an optional extension and was not demonstrated.

## 6. Requirement coverage and remaining limitations

| M5 requirement | Evidence / status |
|---|---|
| p99-driven scale-up and scale-down | Demonstrated complete automatic cycle with separate read workload in AWS |
| New shard handles client traffic | Demonstrated 3714 successful reads during high load |
| Background rebalancing and verified ring change | Demonstrated both directions in read test; delayed scale-out in YCSB |
| Before/after distribution | 80-record read test and final 2140-record YCSB distribution documented |
| Health and build endpoints | Seven nodes verified against deployed revision; recovery to 7/7 targets |
| Ops agent consumes metrics/alerts and proposes action | AWS telemetry plus local Ollama; advisory-only output |
| Fixed YCSB comparison with M2 | Completed A/B |
| Gradual load with autoscaling enabled | All YCSB phases completed; scale-out committed after profile; scale-in not observed in this run |
| Dedicated sudden spike YCSB profile | Not executed |
| Dedicated sustained high-load YCSB profile | Not executed; gradual high phase and earlier read test are supporting evidence only |
| Latency, throughput and nodes over time for YCSB | Partial: phase summaries and topology snapshots available; complete `telemetry.csv` not supplied for this report |

The benchmark portion is therefore partial rather than a full pass of the three-profile requirement. The earlier read-only demonstration must not be relabelled as YCSB. No claim is made that logical scaling adds physical CPU capacity, guarantees cross-host durability, provides zero write downtime or improves performance under every workload.

## 7. Evidence and reproduction

Retain the original output and configurations from these local paths alongside the report:

- `benchmark/results/20261210T111533Z_smoke_w1-r3/`
- `benchmark/results/20261210T111556Z_baseline_w1-r3/`
- `benchmark/results/20261210T113359Z_m5_gradual/` (including `telemetry.csv`, `phases.json`, `final-topology.json` and all phase outputs)
- EC2 `data/m5-aws-ycsb-autoscaling.jsonl`, if available; keep subsequent topology and idle controller output separately from the immutable profile-end snapshot.
- The earlier read autoscaling terminal transcript, monitoring screenshots and AI Ops Agent output. The initial `tee` failed because `data/` did not exist; the supplied terminal transcript is the evidence for that run.

The charts and tables were prepared from the historical repository documents, the supplied read-test transcript and the YCSB/agent/topology outputs shared on 10 December. The raw gradual telemetry CSV was not available when this report was prepared; no synthetic time series was substituted.

Reproduction commands (run only if further validation is required):

```bash
# MacBook; URL points to the deployed AWS coordinator.
bash benchmark/run-ycsb.sh "$URL" smoke w1-r3
bash benchmark/run-ycsb.sh "$URL" baseline w1-r3
# With the EC2 controller running and Prometheus SSH forwarding active:
python benchmark/run-m5-profile.py --url "$URL" --table "$TABLE" --profile gradual
```

Each dynamic profile requires two active shards, no outstanding migration and seven reachable monitoring targets before launch. Do not forcibly remove an active shard or delete volumes to reset a test. The current three-shard topology can be retained; further tests would require a safe scale-in or a separate controlled deployment.
