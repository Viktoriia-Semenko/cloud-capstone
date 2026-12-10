# M5 AWS deployment (isolated fresh stack)

The M2/M3 deployment and benchmark resources are not replaced. The M5 workflow
creates `capstone-m5` in `us-east-1`, reusing `capstone-network` if present.
The workflow refuses to overwrite an existing M5 stack. Deploying another
revision requires a separately planned replacement/backup or in-place update;
this runbook does not automate instance replacement or cross-instance recovery.

## Prerequisites

- Active AWS Academy Cloud Architecting lab and temporary credentials in GitHub
  Actions secrets (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`).
- An EC2 key pair in us-east-1 with its private key available to the operator.
  Do not upload the private key or the generated migration/Grafana credentials.
- Public IPv4 /32 for the operator; permissions and budget for the EC2 size.
- The committed revision must be downloadable from the existing public repository.

Run `Milestone 5 migration CI` successfully before dispatching `Milestone 5 CD`
on main. Choose t3.medium for additional memory headroom (t3.small is available
for matched baseline experiments if resources permit). W=1, R=3. The EBS root
volume is 24 GiB gp3 and encrypted. The deployment signal is sent only after
all initial replicas, version endpoints and monitoring services pass the smoke
check. A failed bootstrap fails the stack; inspect CloudFormation events.

## Verification

Read PublicIp, CoordinatorURL, InstanceId and BuildRevision from the stack outputs.
From the allowed client, check `/health`, `/ready`, `/version`, `/quorum` and
`/shards/topology`. Only the demo API (8080) and SSH (22) are exposed to that /32.
The API is HTTP without general client authentication: use synthetic data only.
Migration requests require a token; do not send it over public HTTP.

SSH as ec2-user with the existing key. Then:

```bash
sudo -i
cd /opt/cloud-capstone
set -a
. ./.env
set +a
bash scripts/verify_m5_deployment.sh "$BUILD_REVISION" 2
free -h
df -h .
docker stats --no-stream
.venv/bin/python -m ops.controller --confirm-capacity
```

The smoke script is intended for a fresh topology, before candidate registration.
The controller defaults to dry run. Only enable `--apply --confirm-capacity`
after inspecting resource headroom and readiness; run load from another SSH
session or the allowed client. The controller is host-side, not a systemd service.
It uses the same Compose project/override through `.env`; the staged group is
not started on initial boot. An active group restarts with Docker; a deliberately
stopped group remains stopped. Do not remove volumes or run `compose down -v`.
Same-instance restart persistence is not instance-loss durability or HA.

For monitoring, use SSH local forwarding (choose unused local ports):

```bash
ssh -N -i ~/path/to/key.pem \
  -L 19090:127.0.0.1:9090 -L 19093:127.0.0.1:9093 \
  -L 13000:127.0.0.1:3000 ec2-user@PUBLIC_IP
```

Open localhost:19090/targets, localhost:19093 and localhost:13000. The Grafana
admin password is in the root-only `.env` on the host. View it privately with
`sudo grep '^GRAFANA_ADMIN_PASSWORD=' /opt/cloud-capstone/.env` if needed; do not
paste it into reports or chat. No public monitoring ports, no credentials in IaC.

To use the already demonstrated local Ollama adviser with AWS telemetry, stop
local Compose services (preserve volumes) and forward 8080, 9090 and 9093 to the
EC2 host's loopback ports instead; keep Ollama local on 11434. Run the adviser
without MIGRATION_TOKEN on the Mac. Do not run the local autoscaler against this
tunnel: the executor must be on the EC2 host. Bedrock is optional and its Academy
access has not been verified. Keep any inference separate from benchmark runs.

## Cleanup and limitations

Check Academy budget, remaining session time and old running instances before
launching. Stop or delete only resources you have explicitly decided to retire.
Deleting the M5 application stack deletes its EC2 root volume and local Docker
data. Keep shared capstone-network while other application stacks depend on it.
This deployment scales logical shards on one EC2 host; it does not add EC2
instances, achieve multi-AZ availability, or guarantee zero write interruption.
Report EC2 type, quorum, actual thresholds, workload and client location with
benchmark results. A t3.medium result is not an apples-to-apples t3.small baseline.
