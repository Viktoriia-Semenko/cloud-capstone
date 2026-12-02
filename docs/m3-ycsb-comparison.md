# Milestone 3 — YCSB Performance Comparison

Date: 2026-12-02

## Environment

- Server: AWS EC2 t3.small, Amazon Linux 2023 (same intended instance type as M2).
- Deployment: Docker Compose, one EC2 instance per quorum configuration.
- Services: Coordinator and two logical shards, each with one leader and two followers.
- Storage: SQLite with an ordered replication log and persistent volumes.
- Client: MacBook Air, macOS; remote HTTP requests.
- Benchmark: YCSB 0.17.0, custom REST binding, one client thread, unlimited target throughput.
- Records per workload: 1,000; measured operations per workload: 1,000.
- Workload A: 50% reads / 50% updates; Workload B: 95% reads / 5% updates.
- Deployment revision: `62ed188aa396679f16b2b118fd51ba4d1eab5248` (reported for the benchmark deployment).
- M2 baseline: `docs/m2-ycsb-baseline.md`.

Each M3 quorum configuration was deployed on a fresh EC2 instance. All six planned workload/configuration combinations ultimately satisfied the zero-failure and full-load criteria: 6,000 successful inserts and 6,000 successful measured operations across the selected runs. The initial W2/R2 attempt is retained as diagnostic evidence; both workloads from the successful repeat replace that attempt in the performance tables.

## Workload A — 50% reads / 50% updates

| Metric | M2 | W1/R3 | W2/R2 | W3/R1 |
|---|---:|---:|---:|---:|
| Throughput (ops/sec) | 3.99 | 8.74 | 5.56 | 4.48 |
| Runtime (seconds) | 250.60 | 114.40 | 179.83 | 223.00 |
| Successful READ operations | 506 | 486 | 495 | 467 |
| Successful UPDATE operations | 494 | 514 | 505 | 533 |
| READ average latency (ms) | 254.90 | 114.11 | 106.00 | 102.85 |
| READ p95 latency (ms) | 496.13 | 131.20 | 120.51 | 114.24 |
| READ p99 latency (ms) | 867.33 | 188.29 | 142.85 | 132.74 |
| UPDATE average latency (ms) | 245.71 | 114.16 | 251.71 | 327.75 |
| UPDATE p95 latency (ms) | 469.50 | 127.62 | 407.81 | 489.98 |
| UPDATE p99 latency (ms) | 864.26 | 148.86 | 462.85 | 516.61 |
| Failed measured operations | 0 | 0 | 0 | 0 |

## Workload B — 95% reads / 5% updates

| Metric | M2 | W1/R3 | W2/R2 | W3/R1 |
|---|---:|---:|---:|---:|
| Throughput (ops/sec) | 3.26 | 8.76 | 8.54 | 8.70 |
| Runtime (seconds) | 306.69 | 114.15 | 117.03 | 114.99 |
| Successful READ operations | 957 | 956 | 941 | 950 |
| Successful UPDATE operations | 43 | 44 | 59 | 50 |
| READ average latency (ms) | 306.75 | 113.82 | 108.06 | 103.18 |
| READ p95 latency (ms) | 704.51 | 128.70 | 129.92 | 117.25 |
| READ p99 latency (ms) | 1047.55 | 168.06 | 199.94 | 156.03 |
| UPDATE average latency (ms) | 300.15 | 115.53 | 255.97 | 334.74 |
| UPDATE p95 latency (ms) | 829.95 | 127.36 | 420.61 | 501.50 |
| UPDATE p99 latency (ms) | 905.73 | 209.41 | 503.30 | 515.33 |
| Failed measured operations | 0 | 0 | 0 | 0 |

YCSB reports latency in microseconds; the tables convert these values to milliseconds.

![alt text](<Screenshot 2026-12-02 at 19.18.31.png>)
![alt text](<Screenshot 2026-12-02 at 19.27.45-1.png>)

## Interpretation

- W1/R3 produced the highest observed throughput in both workloads (8.74 and 8.76 ops/sec). Its write path waits for the leader's durable SQLite commit rather than follower acknowledgements.
- In Workload A, increasing the write quorum from W=1 to W=2 to W=3 increased average UPDATE latency from 114.16 to 251.71 to 327.75 ms. UPDATE p99 rose from 148.86 to 462.85 to 516.61 ms. Throughput fell from 8.74 to 5.56 to 4.48 ops/sec. READ p99 decreased from 188.29 to 142.85 to 132.74 ms as the read quorum became smaller.
- In Workload B, UPDATE average latency rose from 115.53 to 255.97 to 334.74 ms. Average READ latency fell from 113.82 to 108.06 to 103.18 ms, but READ p99 did not decrease monotonically: 168.06, 199.94 and 156.03 ms. Throughput remained within 8.54–8.76 ops/sec, consistent with the read-heavy workload.
- The results are consistent with the expected cost of waiting for durable follower acknowledgements and with the smaller read quorum reducing read fan-out. These are observations from the measured runs, not isolated causal estimates.
- Compared with the historical M2 baseline, every selected M3 run achieved higher throughput and lower READ p99. The throughput improvements, calculated from the reported M2 baseline, were approximately 119.1%, 39.4% and 12.4% for Workload A and 168.7%, 162.1% and 166.8% for Workload B (W1/R3, W2/R2 and W3/R1 respectively). However, M2 was an in-memory implementation tested on a different date. Network latency, EC2 performance, CPU credits and workload sampling may differ, so the improvement cannot be attributed solely to replication or quorum.

## Limitations

The comparison uses one successful run per workload and configuration. W2/R2 was repeated after an incomplete initial attempt; the failure remains part of the experimental record. No confidence intervals are available, and Workload B contains relatively few UPDATE samples, making its UPDATE p99 particularly sensitive to individual observations. All replicas of each deployment shared one EC2 host, so this experiment does not measure cross-host replication or availability-zone failure tolerance. Repeated trials under controlled network conditions would strengthen the comparison.

## Raw results

- W1/R3: `benchmark/results/20261202T191943Z_baseline_w1-r3/`
- W2/R2 (successful repeat, used in both tables): `benchmark/results/20261202T202633Z_baseline_w2-r2/`
- W2/R2 (initial attempt, diagnostic evidence only): `benchmark/results/20261202T193302Z_baseline_w2-r2/`
- W3/R1: `benchmark/results/20261202T195755Z_baseline_w3-r1/`

The tables are based on the recorded M2 baseline and the M3 terminal output. Preserve the original YCSB output, including the failed run, alongside this report.
