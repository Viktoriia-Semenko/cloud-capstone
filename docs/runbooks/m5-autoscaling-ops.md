# M5 latency autoscaler and read-only Ops Agent

Implementation addendum to ADR-016 and ADR-018; local Compose implementation only.
The controller and adviser run in separate host processes. Neither coordinator nor
storage containers receive a Docker socket. The controller uses only the fixed
shard-3 leader/follower group and the authenticated migration API. The adviser has
no mutation API calls, tools or Docker adapter. Run it without MIGRATION_TOKEN.
This is application-level separation, not an OS sandbox for a shared host account.

## Production defaults (ADR-016)

- Coordinator CRUD histogram p99 over 1 minute; minimum 20 observations (Prometheus
  `increase` is extrapolated). Poll every 5 seconds; high >500 ms for 30 seconds;
  low <250 ms for 300 seconds; cooldown 120 seconds after completion or restart.
- Two to three logical shards. Missing/stale metrics, insufficient observations,
  non-ready expected targets, invalid replication telemetry, lag >5s, relevant
  health alerts, active migration or unrecovered fences reset the observation window.
- CPU is not a trigger. Capacity check requires operator confirmation of Docker
  disk headroom, >=512 MiB estimated spare Docker memory and >=1 GiB host free disk.
  These are coarse safeguards, not a guarantee of available VM resources.
- Apply requires explicit flags and MIGRATION_TOKEN. One controller per repository
  via a host file lock. Do not run manual migrations or another controller against
  this cluster concurrently. The controller never deletes volumes. It stops on
  failed provisioning/migration; inspect topology before restarting. A failed
  scale-out may leave a non-authoritative candidate running; do not remove an
  active group. A committed scale-in whose stop fails leaves inactive containers
  running, which is safe for ownership but consumes resources.

## Local smoke test

Use the running Step 10 cluster (two active shards, shard-3 stopped, migration
credentials exported, current images). In each new terminal activate `.venv`.
For the actual executor use the original terminal with the same MIGRATION_TOKEN
as the running coordinator and leaders. Never print or commit this token. Do not
run the old roundtrip script simultaneously. Inspect `docker system df`, Docker
Desktop resources and host disk, before confirming capacity.

Seed once in another terminal:

```sh
TABLE="m5_autoscale_$(date +%s)"
python -m ops.workload --table "$TABLE" --seed
```

Use dry-run first (no mutation):

```sh
python -m ops.controller --confirm-capacity
```

Drive real reads from the workload terminal, record p99 in controller output:

```sh
python -m ops.workload --table "$TABLE" --threads 16 --delay 0 --seconds 120
python -m ops.workload --table "$TABLE" --threads 1 --delay 0.3 --seconds 120
```

Choose demo high/low thresholds from measured separated load regimes, not fake
metrics. The examples below are **overrides, not production defaults**, and may
not trigger on your hardware. Stop the dry-run before starting the live controller.

```sh
python -m ops.controller --apply --confirm-capacity --high 50 --low 20 \
  --up-seconds 15 --down-seconds 30 --cooldown 20 | tee data/m5-autoscale-demo.jsonl
```

Use high-load reads long enough for sustained high p99 and migration. Check
`/shards/topology` for committed generation and three active shards, `/targets`
for ten expected targets, and workload output `reads_shard-3`. Then reduce but
continue traffic long enough for the one-minute histogram window, cooldown and
low-duration test, observing a committed scale-in followed by stopping shard-3.
If the real p99 does not separate, stop the controller and report that no action
was triggered; recalibrate documented thresholds. Never report a dry run as a
successful scale action. `ops.workload` is a smoke test, not the YCSB benchmark.
Use Ctrl-C only when no migration is running; after an interruption inspect
`/shards/topology` and recover via the existing migration runbook if needed.

## Adviser

```sh
env -u MIGRATION_TOKEN python -m ops.adviser --capacity-available
# local Ollama already running, with a model installed:
env -u MIGRATION_TOKEN python -m ops.adviser --model qwen2.5:0.5b --capacity-available
```

Run under real workload for usable samples. Capacity is an operator attestation,
not an agent capability. For low-latency advice use `--observe-seconds 310` with
production defaults or a documented demo observation window. The adviser reads
only allowlisted operational fields: p99, samples, topology generation/membership,
health, alert names (no annotations), logical ownership counts and policy.
It emits observed facts, evidence references, model rationale, preconditions and
an allowlisted recommendation. Unsafe/invalid model output becomes no_action;
model availability failure is explicitly labelled deterministic_fallback.
Adviser rechecks current health/topology after inference. Actual controller cooldown
is not known to the adviser; mandatory preconditions require revalidation.
No optional human-approved execution endpoint is implemented. Model-generated prose
is untrusted and may be inaccurate even when the action/schema is valid.
Ollama API uses local `/api/chat` with JSON schema and stream=false. Live model and
AWS Academy Bedrock availability still require verification. Keep model inference
separate from benchmark runs unless deliberately measuring its resource overhead.
