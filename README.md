# Milestone 1 

## IAM Role analysis (Task 1)

### Environment

The project was completed in the AWS Academy Cloud Architecting Sandbox, in the `us-east-1` region.

The assignment refers to `LabRole`, but this role wasn't found in the available IAM roles. The actual assumed role in this sandbox is `voclabs`. Therefore, the IAM permission analysis was performed using `voclabs`.

### Role Identification

The current identity was verified using AWS CLI:

```bash
aws sts get-caller-identity
```
<img width="654" height="205" alt="Screenshot 2026-11-01 at 15 17 26" src="https://github.com/user-attachments/assets/eeb1f6a8-1705-498c-be95-8b05ac1ee20f" />

The returned ARN confirmed the assumed role `voclabs`

### IAM Policies

The following command was used to identify attached managed policies:

```bash
aws iam list-attached-role-policies --role-name voclabs
```
<img width="585" height="171" alt="Screenshot 2026-11-01 at 12 54 35" src="https://github.com/user-attachments/assets/b5fd1a4d-f411-4329-8343-6df028a4bf34" />

**Result:** The managed policy `ReadOnlyAccess` was attached to the role

Inline policies were checked using:

```bash
aws iam list-role-policies --role-name voclabs
```
<img width="465" height="121" alt="Screenshot 2026-11-01 at 12 59 45" src="https://github.com/user-attachments/assets/6983f480-e27e-482a-88a6-b65d2429d6c5" />

**Result:** One inline policy was found: `Pvoclabs`.

However, retrieving its content was denied.
<img width="1401" height="128" alt="Screenshot 2026-11-01 at 13 01 30" src="https://github.com/user-attachments/assets/aa0325c8-ab4f-4113-a9e6-90be05415af7" />

### Verified Permissions and Restrictions

| AWS Action | Result | Verification Method |
|---|---|---|
| `sts:GetCallerIdentity` | Allowed | AWS CLI |
| `iam:ListRoles` | Allowed | AWS Console |
| `iam:ListAttachedRolePolicies` | Allowed | AWS CLI |
| `iam:ListRolePolicies` | Allowed | AWS CLI |
| `ec2:DescribeVpcs` | Allowed | AWS CLI |
| `iam:GetRole` | Explicit Deny | AWS Console |
| `iam:GetRolePolicy` | Explicit Deny | AWS CLI |

### Analysis

The `voclabs` role allows several operations for listing and viewing AWS resources. However, certain IAM operations are explicitly denied by identity-based policies. For example, attempting to retrieve details of an IAM role using `iam:GetRole` resulted in an explicit deny. Similarly, attempting to retrieve the inline policy `Pvoclabs` using `iam:GetRolePolicy` returned `AccessDenied`.
The exact policy statement responsible for these denials could not be identified because access to the relevant policy content was restricted.

### Conclusion

The custom read-only IAM policy and assumable role required by Tasks 2 and 3 were defined separately in `infra/iam-readonly.yaml`. The template was successfully validated using AWS CloudFormation but wasn't deployed.

---

## Service quotas (Task 6)

The service quotas were reviewed in the AWS Academy Cloud Architecting Sandbox using AWS CLI in the `us-east-1` region.

| Service | Quota | Limit | Current Usage / Requirement | Screenshot |
|---|---|---|---|---|
| Amazon EC2 | Running On-Demand Standard instances | 256 vCPUs | Estimated 6 vCPUs for Milestone 2 |<img width="733" height="218" alt="Screenshot 2026-11-01 at 14 40 38" src="https://github.com/user-attachments/assets/d7157e70-bc52-474b-a0a6-db83c319cc0c" /> |
| Amazon VPC | VPCs per Region | 5 | 2 VPCs currently exist (default + capstone) | <img width="596" height="224" alt="Screenshot 2026-11-01 at 14 42 29" src="https://github.com/user-attachments/assets/885a8968-098b-4d2b-984c-300a352f05e6" /> |
| Amazon VPC | Subnets per VPC | 200 | 3 subnets created |<img width="458" height="199" alt="Screenshot 2026-11-01 at 14 44 23" src="https://github.com/user-attachments/assets/0b8dd0d3-e59d-456f-acb6-c230e22c60a3" /> |


### Analysis

Milestone 2 will require one Coordinator and two Shards.

Assuming each component runs on an EC2 `t3.micro` instance with 2 vCPUs, the total requirement is 6 vCPUs.

The EC2 quota of 256 vCPUs is sufficient for this configuration. The existing VPC and subnet quotas are also sufficient.

However, the AWS Academy Sandbox may impose additional restrictions on instance types, available services, and resource creation that are not reflected in standard AWS Service Quotas.

**Conclusion:**  reviewed quotas are not expected to limit the proposed Milestone 2 infrastructure. The main potential constraints are sandbox-specific restrictions and the available credit budget.

---

## Monthly budget estimate (Task 7)

### Infrastructure Assumptions

The estimated infrastructure for Milestone 2 consists of:

- 1 EC2 `t3.micro` instance for the Coordinator
- 2 EC2 `t3.micro` instances for the Shards
- 3 EBS gp3 volumes of 8 GiB each
- 1 public IPv4 address for the Coordinator
- AWS Region: `us-east-1`
- Operating system: Linux
- Pricing model: On-Demand
- Monthly runtime: 730 hours

These resources represent a proposed minimal configuration for cost estimation, not an already deployed Milestone 2 environment.

### Estimated Monthly Costs

| Resource | Calculation | Monthly Cost |
|---|---|---|
| EC2 Coordinator | 730 × $0.0104 | $7.59 |
| EC2 Shard 1 | 730 × $0.0104 | $7.59 |
| EC2 Shard 2 | 730 × $0.0104 | $7.59 |
| EBS gp3 storage | 24 GiB × $0.08 | $1.92 |
| Public IPv4 address | 730 × $0.005 | $3.65 |
| **Total** | | **$28.35** |

### Sandbox Budget Comparison

- **Available sandbox credit ceiling:** $20.00
- **Estimated monthly infrastructure cost:** $28.35
- **Amount exceeding the credit ceiling:** $8.35

The proposed infrastructure would exceed the available sandbox credits if operated continuously for an entire month.

### Cost Optimisation

To reduce costs, the EC2 instances will run only during development and testing sessions instead of continuously.

Assuming 160 hours of EC2 runtime per month, 24 GiB of EBS storage retained throughout the month, and one public IPv4 address used only during those 160 hours:

| Resource | Estimated Cost |
|---|---|
| 3 EC2 instances × 160 hours | $4.99 |
| EBS gp3 storage (24 GiB) | $1.92 |
| Public IPv4 (160 hours) | $0.80 |
| **Total** | **$7.71** |

This reduced-runtime scenario fits within the $20 sandbox credit ceiling, assuming sufficient credits remain available.

The estimate excludes potential additional charges for data transfer, CPU credits, monitoring, and other services. AWS Academy restrictions and any applicable free-tier benefits may affect actual charges.

### Conclusion

The full-month infrastructure estimate exceeds the sandbox budget. Running the infrastructure only when needed is a more suitable approach for Milestone 2

### Pricing References

- [AWS EC2 T3 Pricing](https://aws.amazon.com/ec2/instance-types/t3/)
- [AWS EBS Pricing](https://aws.amazon.com/ebs/pricing/)
- [AWS VPC and Public IPv4 Pricing](https://aws.amazon.com/vpc/pricing/)

---

## Infrastructure Reproducibility (Task 8)

The network infrastructure was deployed using AWS CloudFormation in the `us-east-1` region.

**Stack name:** `capstone-network`  
**IaC template:** `infra/network.yaml`

### Recreation еest

1. The network stack was successfully deployed using CloudFormation.
2. The stack was deleted using AWS CLI.
3. After deletion completed, the same CloudFormation template was used to recreate the network.
4. The recreation completed successfully

### Results

| Metric | Result |
|---|---|
| Initial deployment time | 66.336 seconds |
| Recreation time | 36.284 seconds |
| Recreation status | Successful |
| Errors during recreation | None reported |
<img width="470" height="197" alt="Screenshot 2026-11-01 at 15 01 24" src="https://github.com/user-attachments/assets/736845ae-46e7-41a8-b5bd-d7d79b103aa1" />
<img width="679" height="343" alt="Screenshot 2026-11-01 at 15 01 29" src="https://github.com/user-attachments/assets/12a9ded7-a900-4ee5-9043-91a7035f756d" />


### Conclusion

The network infrastructure was initially deployed using AWS CloudFormation. After deleting the stack, I successfully recreated it using the same YAML template and deployment command. Both deployments were automated, and no manual resource configuration was required. This demonstrates the reproducibility of my Infrastructure as Code approach.

## AI Architecture Design Review

**AI reviewer:** ChatGPT (GPT-6)  
**Reviewed architecture:** AWS CloudFormation network stack in `us-east-1`

### AI Critique 1: Single public subnet

The network contains only one public subnet in `us-east-1a`, while the private subnets are distributed across two Availability Zones. This may limit high availability for future public-facing components, such as an Application Load Balancer.

**AI recommendation:** consider adding a second public subnet in another Availability Zone if the future application requires multi-AZ public access.

### AI Critique 2: No Outbound Internet Access for Private Subnets

The private subnets have only local VPC routing, with no NAT Gateway or VPC endpoints.Future application instances may need outbound connectivity to download packages, access external services, or retrieve container images.

**AI recommendation:** reconsider outbound connectivity when implementing Milestone 2, using NAT Gateway or appropriate VPC endpoints if required.

### AI Critique 3: Monthly Cost Exceeds Available Credits

The estimated cost of continuously running the proposed Milestone 2 infrastructure is $28.35 per month, exceeding the $20 sandbox credit ceiling. This creates a risk of exhausting available credits.

**AI recommendation:** Run the infrastructure only during development and testing, monitor remaining credits, and remove resources when they are no longer required.

### My review and secisions

#### 1. Single Public Subnet - ACCEPT and postpone

I agree with the AI critique that having only one public subnet may limit high availability in future milestones. However, Milestone 1 only requires a network with public and private subnets. Our current infrastructure meets this requirement, and we do not deploy a public-facing load balancer at this stage.

#### 2. No Outbound Internet Access for Private Subnets - REJECT FOR MILESTONE 1

I understand that private instances may need outbound internet access in future milestones. However, Milestone 1 explicitly requires private subnets for internal communication. Our private subnets have local VPC routing and do not require internet connectivity at this stage. Adding a NAT Gateway now would introduce unnecessary costs, especially considering the limited $20 sandbox budget.

#### 3. Infrastructure Cost Exceeds Sandbox Credits - ACCEPT

I agree with the AI critique that continuously running the proposed Milestone 2 infrastructure would exceed our sandbox budget.
The estimated monthly cost is $28.35, while the available sandbox credit ceiling is $20. Since this is an educational project, the infrastructure doesnt need to run continuously. Our reduced-runtime estimate of 160 hours per month is approximately $7.71, excluding additional charges. I will run the infrastructure only during development and testing, monitor remaining credits, and stop or delete billable resources when they are not needed. I will also account for storage costs that continue while instances are stopped.


------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------

# Milestone 2 — Sharding the Load

## 1. Overview

Milestone 2 extends the infrastructure developed in Milestone 1 with a sharded key-value store.

The system consists of a Coordinator and two storage Shards. The Coordinator exposes a REST JSON API, manages table definitions and shard registration, and routes record operations using consistent hashing.

**Implemented functionality:**

- Table registration and record CRUD operations
- Single-node mode when no shards are registered
- Two storage shards with automatic startup registration
- SHA-256 consistent hashing with 100 virtual nodes per shard
- Docker Compose for local development
- AWS deployment using CloudFormation
- Automated Python and Java integration tests through GitHub Actions
- YCSB Workload A and B performance benchmarking

## 2. Architecture

```text
                 HTTP Client / YCSB
                         |
                         v
                 Coordinator (FastAPI)
                       :8080
                         |
                Consistent Hash Ring
                         |
                 +-------+-------+
                 |               |
                 v               v
              Shard 1         Shard 2
               :8001           :8002
```

The Coordinator calculates a hash from the table name and record key, then selects the responsible Shard using a consistent hashing ring.

The system uses SHA-256 and 100 virtual nodes per physical shard (200 ring positions in total).

Shards register with the Coordinator automatically during startup.

Both reads and writes are routed to the selected Shard. Shard storage is currently in-memory.

## 3. Project Structure

```text
api/                 OpenAPI specification
coordinator/         REST API, routing and consistent hashing
shard/               Internal key-value storage service
infra/               AWS CloudFormation templates
benchmark/           YCSB binding, workloads and results
tests/               Python tests
docs/adr/            Architecture Decision Records
openspec/changes/    OpenSpec proposals and specifications
.github/workflows/   GitHub Actions CI
```

## 4. Running Locally

### Prerequisites

- Docker and Docker Compose
- Python 3.12 for local tests
- Java 17 and Maven for YCSB

Clone the repository:

```bash
git clone https://github.com/Viktoriia-Semenko/cloud-capstone.git
cd cloud-capstone
```

Build and start the services:

```bash
docker compose up -d --build
```

Check container status:

```bash
docker compose ps
```

Verify the Coordinator:

```bash
curl http://localhost:8080/health
```

Expected response:

```json
{"status":"ok","service":"coordinator"}
```

Local service endpoints:

| Service | Address |
|---|---|
| Coordinator | http://localhost:8080 |
| Swagger UI | http://localhost:8080/docs |
| Shard 1 | http://localhost:18001 |
| Shard 2 | http://localhost:18002 |

Shards are registered with the Coordinator on startup.

To stop the application:

```bash
docker compose down
```

## 5. API Verification

The Coordinator supports the following operations:

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Check Coordinator health |
| POST | `/tables` | Register a table |
| POST | `/tables/{table}/records` | Create a record |
| GET | `/tables/{table}/records/{key}` | Read a record |
| GET | `/tables/{table}/records/{key}/exists` | Check whether a record exists |
| PUT | `/tables/{table}/records/{key}` | Replace a record's value |
| DELETE | `/tables/{table}/records/{key}` | Delete a record |
| POST | `/shards/register` | Register a storage Shard |

### Example: Create a table

```bash
curl -X POST http://localhost:8080/tables \
  -H "Content-Type: application/json" \
  -d '{"name":"students","partition_key":"student_id"}'
```

Expected status: `201 Created`.

### Create a record

```bash
curl -X POST http://localhost:8080/tables/students/records \
  -H "Content-Type: application/json" \
  -d '{"key":"101","value":{"name":"Anna","subject":"Math"}}'
```

Expected status: `201 Created`.

### Read the record

```bash
curl http://localhost:8080/tables/students/records/101
```

Expected status: `200 OK`.

### Update the record

```bash
curl -X PUT http://localhost:8080/tables/students/records/101 \
  -H "Content-Type: application/json" \
  -d '{"value":{"name":"Anna","subject":"Physics"}}'
```

Expected status: `200 OK`.

### Delete the record

```bash
curl -i -X DELETE \
  http://localhost:8080/tables/students/records/101
```

Expected status: `204 No Content`.

Reading the deleted record should return `404 Not Found`.

## 6. Sharding Verification

The hashing algorithm assigns keys to Shards based on the table name and record key.

For the configured ring:

| Record | Assigned Shard |
|---|---|
| `students/101` | `shard-1` |
| `students/103` | `shard-2` |

These assignments were verified using the implementation in `coordinator/hash_ring.py`.

To inspect storage directly during local development, first create both records through the Coordinator, then query the internal Shard endpoints:

```bash
curl http://localhost:18001/internal/tables/students/records/101
```

```bash
curl http://localhost:18002/internal/tables/students/records/103
```

The expected records should be present on their assigned Shards. Requests to the other Shard should return `404`.

In the AWS deployment, Shard ports are not publicly exposed.

## 7. AWS Deployment

The system was deployed in the AWS Academy Cloud Architecting Sandbox, in region `us-east-1`.

### Infrastructure

Two CloudFormation stacks are used:

| Stack | Purpose |
|---|---|
| `capstone-network` | VPC, public/private subnets, internet gateway and routing |
| `capstone-application` | EC2 instance and application Security Group |

The application runs on one `t3.small` EC2 instance with Amazon Linux 2023.

Docker Compose runs three containers:

- Coordinator
- Shard 1
- Shard 2

This is logical sharding on a shared host rather than physical separation across EC2 instances.

The application Security Group permits inbound TCP port 8080 only from the configured client IPv4 CIDR.

### Deployment method

Infrastructure is defined in:

```text
infra/network.yaml
infra/application.yaml
```

Deployment is performed using AWS CLI in CloudShell with the current Sandbox session's permissions.

The CloudShell deployment helper is:

```bash
scripts/deploy-cloudshell.sh
```

Example invocation after obtaining the latest project files in CloudShell:

```bash
bash scripts/deploy-cloudshell.sh YOUR_PUBLIC_IPV4/32
```

Replace the placeholder with the current public IPv4 address of the client machine.

The deployment helper is intended to deploy the network and application stacks without storing AWS credentials in GitHub. Its deployment behaviour must be validated in the active Sandbox session.

EC2 User Data installs Docker, Docker Compose and Buildx, downloads the application from GitHub, and starts the containers.

After deployment, retrieve `CoordinatorURL` from the `capstone-application` CloudFormation Outputs and verify:

```bash
curl http://EC2_PUBLIC_IP:8080/health
```

The `/health` request should be sent from the client IP permitted by the Security Group.

**AWS Sandbox limitation:** resources may be removed when a Sandbox session ends. The infrastructure can be recreated from CloudFormation templates.

### Cleanup

To avoid unnecessary Sandbox costs, delete the application stack after testing:

```bash
aws cloudformation delete-stack \
  --stack-name capstone-application \
  --region us-east-1

aws cloudformation wait stack-delete-complete \
  --stack-name capstone-application \
  --region us-east-1
```

The network stack can be retained for subsequent milestones.

## 8. Testing and Continuous Integration

### Python tests

Run from the repository root:

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```

The Python test suite verifies API behaviour, consistent hashing, Shard registration and request routing.

### Java YCSB integration tests

Start the local Docker services first, then run:

```bash
COORDINATOR_URL=http://localhost:8080 \
mvn -f benchmark/ycsb-binding/pom.xml clean test
```

The integration test verifies INSERT, READ, UPDATE and DELETE through the Java binding.

### GitHub Actions CI

Workflow: `.github/workflows/ci.yml`

CI runs automatically on pushes to `main` and pull requests.

It installs Python and Java dependencies, runs Python tests, starts Docker Compose, checks Coordinator health and executes Java integration tests.

The GitHub Actions CI workflow was successfully executed during Milestone 2.

### Deployment automation limitation

GitHub-hosted deployment to AWS is not active because the project does not provide AWS credentials to GitHub Actions and the Academy Sandbox restricts IAM configuration.

Instead, deployment is initiated from authenticated AWS CloudShell using Infrastructure as Code.

Therefore, automated CI is verified, while fully automated GitHub-to-AWS CD remains an outstanding limitation.

## 9. YCSB Performance Benchmark

The project uses **YCSB 0.17.0** with a custom Java binding for the Coordinator REST API.

Two workload profiles are implemented:

| Workload | READ | UPDATE |
|---|---:|---:|
| A — Update-heavy | 50% | 50% |
| B — Read-heavy | 95% | 5% |

The benchmark uses full-record updates because the Coordinator's PUT operation replaces the record's value.

SCAN is not supported by the current API.

### Run a local smoke test

```bash
./benchmark/run-ycsb.sh http://localhost:8080 smoke
```

The smoke test uses 30 records and 20 measured operations per workload.

### Run the AWS baseline

After deploying the AWS application:

```bash
./benchmark/run-ycsb.sh http://EC2_PUBLIC_IP:8080 baseline
```

The baseline uses:

- 1,000 records per workload
- 1,000 measured operations per workload
- One client thread
- No target throughput limit

### Milestone 2 baseline results

Date: 15 November 2026

| Metric | Workload A | Workload B |
|---|---:|---:|
| Throughput (ops/sec) | 3.99 | 3.26 |
| READ operations | 506 | 957 |
| UPDATE operations | 494 | 43 |
| READ average latency (ms) | 254.90 | 306.75 |
| READ p95 latency (ms) | 496.13 | 704.51 |
| READ p99 latency (ms) | 867.33 | 1047.55 |
| Failed measured operations | 0 | 0 |

Both workloads completed successfully.

The benchmark client ran on a MacBook and communicated with AWS over the public internet. The measurements therefore include network latency.

These results form the baseline for comparisons in Milestones 3 and 5.

Detailed results: `docs/m2-ycsb-baseline.md`

Raw benchmark outputs: `benchmark/results/20261115T185738Z_baseline/`

## 10. Architecture Decisions and Limitations

Architecture Decision Records are located in `docs/adr/`.

Key decisions include:

- REST JSON API implemented with FastAPI
- SHA-256 consistent hashing
- 100 virtual nodes per Shard
- String partition keys
- Single-EC2 deployment topology for AWS Sandbox
- Custom Java binding for YCSB benchmarking

### Current limitations

- All three services share a single EC2 instance.
- Storage is in memory and is not durable.
- The Coordinator is a single point of failure and potential bottleneck.
- Replication and automatic data migration are not implemented.
- Adding a Shard changes the hash ring but does not migrate existing records.
- The API does not provide authentication or HTTPS.
- AWS deployment is manually initiated from CloudShell.
- Benchmark latency includes client-to-AWS network overhead.

These limitations are intentional or documented trade-offs for the current milestone and provide a basis for future improvements.

## 11. Changes Since Milestone 1

Milestone 1 focused on IAM analysis, AWS network infrastructure, CloudFormation, service quotas and cost estimation.

Milestone 2 adds:

1. A functional REST key-value store.
2. A Coordinator with consistent hashing.
3. Two automatically registered storage Shards.
4. Docker-based local and AWS application deployment.
5. Automated unit and integration tests.
6. GitHub Actions CI.
7. A reproducible YCSB performance baseline.

The existing Milestone 1 infrastructure is reused rather than replaced.

## 12. Supporting Documentation

- `api/openapi.yaml` — public API specification
- `openspec/changes/m2-sharding-the-load/` — design proposal and requirements
- `docs/adr/` — architectural decisions
- `docs/m2-aws-verification.md` — AWS deployment and functional verification
- `docs/m2-ycsb-baseline.md` — YCSB results and interpretation

The implementation, benchmark configurations, IaC templates and recorded measurements provide evidence for the Milestone 2 defence.

------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------

# Milestone 3 — Adding durability with replication (in progress)

## Task 1 — Replica-set topology

The topology uses two logical shards with three independent storage processes each: one fixed leader and two followers. Only logical shard IDs participate in the consistent hash ring. The public CRUD interface remains unchanged. Followers reject direct client writes and replicate the leader’s durable ordered log. Tasks 2–4 describe storage, offset recovery and quorum operations.

Local verification (use a disposable dataset; existing M2 records are in memory):

```bash
python -m pytest -q
docker compose up --build -d
docker compose ps
curl -fsS http://localhost:8080/ready
curl -fsS http://localhost:8080/replica-sets | python -m json.tool
```

Expect two logical shards, six registered replicas and 200 virtual hash positions. `/ready` checks initial registration, not ongoing liveness. All processes run on one host in both local and AWS deployments. The AWS benchmark deployment is documented below.

## Task 2 — Durable leader storage and event log

Every storage process now opens its own SQLite database (`SHARD_DB_PATH`), with a separate named Docker volume per replica in both Compose configurations. Leader mutations update the materialised record and append an event in one transaction (`BEGIN IMMEDIATE`, WAL, `synchronous=FULL`). With W=1, a successful client write means the leader's local transaction committed. Task 4 describes the additional acknowledgements required for W>1. Public REST responses remain unchanged. A deletion retains a versioned tombstone, and recreating the same key continues its version counter.

The leader provides `GET /internal/replication/log?after=0&limit=100`, returning `events` and `next_offset`. The `after` value is an exclusive sequence cursor; `limit` is 1–1000. Each event contains `sequence`, `table`, `key`, `operation`, `value`, `version` and `deleted`. Reading a page is non-destructive, so multiple followers can independently consume the same log. `GET /internal/tables/{table}/records/{key}/state` returns `key`, `value`, `version` and `deleted`; version 0 represents a key never written. These internal interfaces are not part of the public Coordinator API. Local leader ports 18001 and 18002 are bound to loopback for demonstration only.

Verification (from the repository root with Docker Compose and Python dependencies installed):

```bash
python -m pytest -q
docker compose up --build -d
DEMO_TABLE="m3_task2_$(date +%s)"
python scripts/verify_m3_task2.py before --table "$DEMO_TABLE"
docker compose restart shard-1 shard-2
python scripts/verify_m3_task2.py after --table "$DEMO_TABLE"
```

The script deliberately keeps the Coordinator running: its table catalogue is still in memory. It tests each leader directly on a disposable table to validate both logs independently, then verifies the public API separately. It checks version continuity after deletion/recreation, pagination, rejected mutations, durable state and log after restart. Run both phases with the same unique table name; use a fresh name to repeat the demo. Named volumes survive container removal unless explicitly removed (`docker compose down -v` deletes them). Do not use `-v` when testing durability.

Tasks 3–4 add follower replay, durable offsets, configurable quorums and read repair. A local SQLite commit is not protection against loss of the EC2 instance or volume; explicit application-stack replacement destroys the local data. The M2 limitations above describe the historical baseline, not the current leader storage implementation.

## Task 3: follower synchronisation

Each follower polls its fixed leader's append-only event log in batches of 100.
Its independent SQLite database persists the applied record state and last offset
in one transaction. Duplicate events are skipped and gaps are rejected. On
restart the worker starts from the stored offset, not zero. The polling interval
is 0.25 seconds by default. Failures are retried; this interval is not a guarantee
of maximum replication lag.

The internal `GET /internal/replication/status` endpoint exposes the leader's
latest sequence or the follower's durable offset, startup offset and latest error.

The public READ and EXISTS operations accept `?consistency=eventual` to rotate
among the three replicas of the selected shard. The response header
`X-Replica-Id` identifies the serving replica. Unreachable replicas are skipped;
a valid not-found result may be stale and is not retried. The final default
is the configured quorum mode described in Task 4.

### Verify replication and recovery locally

```bash
docker compose up --build -d
curl -fsS http://localhost:8080/ready
DEMO_TABLE="m3_task3_$(date +%s)"
docker compose exec -T coordinator python - before --table "$DEMO_TABLE" < scripts/verify_m3_task3.py
docker compose stop shard-1-follower-1
docker compose exec -T coordinator python - outage --table "$DEMO_TABLE" < scripts/verify_m3_task3.py
docker compose start shard-1-follower-1
docker compose exec -T coordinator python - after --table "$DEMO_TABLE" < scripts/verify_m3_task3.py
```

Run the three phases with the same unique table and without concurrent writes.
The test checks both replica sets, two reads per replica when all are available,
continued operation during a follower outage and recovery of exactly two missing
events including a tombstone. Do not remove volumes between phases.


## Task 4: Configurable quorum and read repair

The default strict configuration is N=3, W=1, R=3. Set `WRITE_QUORUM` and
`READ_QUORUM` in the environment before starting Compose to select W=2/R=2
or W=3/R=1. Both the coordinator and leaders use the same W setting. A
configuration that violates W+R>N is rejected by the coordinator. Restart the
whole Compose stack when changing settings; keep volumes and register a new
test table because the coordinator's table catalogue is still in memory.

```bash
export WRITE_QUORUM=2 READ_QUORUM=2
docker compose down
docker compose up --build -d
curl -fsS http://localhost:8080/quorum
```

The leader commits the local record and log atomically, then for W>1 waits for
at least W-1 distinct followers to report a durable offset at or beyond the
mutation's sequence. A timeout returns HTTP 503; the mutation may already be
stored and replayed later. This is not a distributed atomic commit protocol.

Default READ and EXISTS query R distinct replicas in rotating order, compare
versions and return the newest state, including tombstones. An insufficient
quorum returns HTTP 503. `consistency=eventual` reads one available replica
and may be stale; `consistency=leader` bypasses the quorum. Successful quorum
reads expose `X-Quorum-Replicas`, `X-Record-Version`, and
`X-Repaired-Replicas` headers. The last header is empty if no repair was applied.

Read repair writes a newer snapshot to a stale follower in a SQLite transaction.
It never advances the log offset: subsequent ordered replay skips older record
versions and continues applying unrelated events. A stale repair cannot replace
a newer value. Equal-version conflicts return errors rather than being resolved.
The internal repair API is trusted within the Compose network, not a public
client API. This design has no automatic leader failover, no guarantee of
linearizability, and no guarantee against loss of the entire EC2 host.

Run the verification for any strict configuration (use a fresh table):

```bash
DEMO_TABLE="m3_task4_$(date +%s)"
docker compose exec -T coordinator python - before --table "$DEMO_TABLE" < scripts/verify_m3_task4.py
docker compose stop shard-1-follower-1
docker compose exec -T coordinator python - outage --table "$DEMO_TABLE" < scripts/verify_m3_task4.py
docker compose start shard-1-follower-1
docker compose exec -T coordinator python - after --table "$DEMO_TABLE" < scripts/verify_m3_task4.py
```

CI runs a separate quorum matrix job for all three strict configurations in
addition to the existing Python, leader durability, follower recovery and Java
integration jobs. The Java tests are not performance benchmarks.

## YCSB benchmark

The original YCSB binding and Workloads A and B are reused with 1,000 records, 1,000 measured operations, one thread and unlimited target throughput. The reference measurements are in `docs/m2-ycsb-baseline.md`.

Deploy the same committed revision to an isolated `capstone-m3-benchmark` stack on a t3.small EC2 instance using `deploy-cloudshell.sh` or the manual Milestone 3 CD workflow. Use W/R pairs 1/3, 2/2 and 3/1. Benchmark from the same client location and keep the server type, region, workloads and settings consistent with M2. Each configuration starts on a fresh benchmark instance; do not replace an application stack containing data you need.

```bash
bash benchmark/run-ycsb.sh "$URL" baseline w1-r3
```

Repeat with the corresponding URL and label for `w2-r2` and `w3-r1`. The script checks the quorum before and after the run and validates the successful load and measured operation counts. Save the three reported result directories. Generate the comparison after all runs:

```bash
python3 benchmark/summarise-m3.py --runs "$RUN_W1" "$RUN_W2" "$RUN_W3" > docs/m3-ycsb-comparison.md
```

Inspect the comparison and add an interpretation based on the measured results. Retain the original output and configuration files. Delete the disposable benchmark stack after testing. Local Docker volumes are not protection against EC2 replacement. Merkle anti-entropy was not implemented because it is optional.

------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------
------------------------------------------------------------------------------------------------------------------------

# Milestone 4 — Monitoring and handling failures

## Task 1.1 — HTTP metrics collection

The coordinator and each of the six replicas expose Prometheus metrics on an
internal HTTP listener (`METRICS_PORT=9100`). The public coordinator API does not
serve metrics. Both Compose configurations run Prometheus with a five-second
scrape interval and seven static targets; the local configuration publishes the
Prometheus UI on loopback only, while the AWS configuration has no published
monitoring ports. Metrics history is stored in a named volume (seven days or
256 MB of retained blocks, whichever limit is reached first).

- `capstone_http_requests_total`: completed requests, including client errors.
- `capstone_http_server_errors_total`: requests returning 5xx.
- `capstone_http_request_duration_seconds`: histogram of elapsed time in seconds,
  including boundaries at 0.25, 0.5 and 1 second.

Labels use service, configured shard/replica IDs, route template, HTTP method,
traffic category and status class. Raw URLs, keys and payloads are never labels.
The `crud` category covers record operations (including EXISTS and shard state
reads for quorum); health, table registration, administration, log polling and
read repair are separate. The coordinator is the client-facing SLI; replica
metrics describe internal traffic and must not be added to client throughput.

### Local verification

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
docker compose config --quiet
docker compose up --build -d
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
curl -fsS http://localhost:8080/ready
```

Wait for readiness and open `http://127.0.0.1:9090/targets`. All seven targets
should be UP. Generate traffic using a unique table (no existing data is changed):

```bash
TABLE="m4_metrics_$(date +%s)"
curl -fsS -X POST http://localhost:8080/tables \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"$TABLE\",\"partition_key\":\"id\"}"

sleep 10
curl -fsS -X POST "http://localhost:8080/tables/$TABLE/records" \
  -H 'Content-Type: application/json' -d '{"key":"demo","value":{"n":1}}'
for i in $(seq 1 20); do
  curl -fsS "http://localhost:8080/tables/$TABLE/records/demo" >/dev/null
done

curl -s -o /dev/null -w '%{http_code}\n' "http://localhost:8080/tables/$TABLE/records/missing"
sleep 10
```

In the Prometheus query UI, run the following expressions (the one-minute window
means traffic will eventually age out). Replace `0.99` with `0.50` or `0.95` for
p50/p95. Histogram estimates are in seconds; multiply by 1000 for milliseconds.

```promql
histogram_quantile(0.99, sum by (service, le) (rate(capstone_http_request_duration_seconds_bucket{traffic="crud"}[1m])))
sum by (service) (rate(capstone_http_requests_total{traffic="crud"}[1m]))
sum by (service) (rate(capstone_http_server_errors_total{traffic="crud"}[1m])) / sum by (service) (rate(capstone_http_requests_total{traffic="crud"}[1m]))
sum by (service, status_class) (rate(capstone_http_requests_total{traffic="crud"}[1m]))
up{job=~"capstone-.*"}
```

For per-replica diagnosis add `shard_id, replica_id` to the relevant grouping.
A zero denominator indicates no eligible traffic: the ratio/percentile is
undefined, not an achieved SLO. Static target inventory preserves `up=0` for
unavailable nodes. Replication lag, record counts, readiness telemetry, Grafana,
alert rules and JSON trace correlation are implemented in subsequent steps.

The metrics listener is enabled by Compose; direct Python runs can opt in via
`METRICS_PORT`. The implementation assumes one Uvicorn process per container,
consistent with the existing deployment. AWS verification is still required.

### Structured logs and request correlation

Coordinator and shard HTTP request logs are single-line JSON. They contain UTC
`timestamp`, `level`, `event`, `service`, `shard_id`, `replica_id`, `trace_id`,
route template, HTTP method, status and `duration_ms`. A valid `X-Trace-ID` is a
non-zero 32-character lowercase hexadecimal string; missing, invalid or repeated
headers are replaced with a generated ID. Responses return the accepted ID.
The internal HTTP client propagates it through fan-out, quorum calls and read
repair. A follower poll starts its own trace context; applied batches, retry and
recovery events can be correlated with the leader's replication-log request.
This is request correlation, not full distributed span tracing or authentication.
Application logs omit keys, values, credentials, raw paths and exception messages.
Uvicorn access logging is disabled in Compose and the image default, and HTTPX
INFO URL logging is suppressed. Uvicorn lifecycle messages remain ordinary text.
For unexpected request exceptions before response start the client gets a generic
500 and a trace ID; the log records the exception class only. Failures after
response start are still propagated to the server.

Verify after `docker compose up --build -d --force-recreate` (the coordinator's
in-memory table catalogue is reset on restart, so create a fresh demo table):

```bash
TABLE="m4_trace_$(date +%s)"
TRACE=$(python -c 'import uuid; print(uuid.uuid4().hex)')
curl -fsS -X POST http://localhost:8080/tables \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"$TABLE\",\"partition_key\":\"id\"}"
curl -fsS -X POST "http://localhost:8080/tables/$TABLE/records" \
  -H 'Content-Type: application/json' -d '{"key":"demo","value":{"n":1}}'
curl -i -H "X-Trace-ID: $TRACE" \
  "http://localhost:8080/tables/$TABLE/records/demo"
docker compose logs --since 5m --no-color | grep "$TRACE"
```

The read response should include `X-Trace-ID`; under W=1/R=3 a successful strict
read should produce a coordinator log and three replica logs for the same ID.
An invalid ID (`X-Trace-ID: invalid`) should return a newly generated ID. Logs
can be inspected with `docker compose logs --since 1m --no-color`; routine
replication polling produces frequent entries. Do not store sensitive values in
trace headers. Trace IDs are not Prometheus labels.

### M4 — Grafana dashboard (Task 1.3)

Start/rebuild the existing stack (`docker compose up --build -d`). Grafana is provisioned
from `monitoring/grafana/` and queries Prometheus internally. Open
<http://127.0.0.1:3000/d/capstone-m4> (user `admin`, local demo password
`capstone-local-demo`). Set `GRAFANA_ADMIN_PASSWORD` before the first start for a
non-demo deployment; Grafana persists its initial credentials in `grafana-data`.
Both Compose files bind Grafana to loopback only; use authorised tunnel/local access
on EC2. Do not open port 3000 to the internet. Prometheus remains private on AWS.

The dashboard includes request latency quantiles, throughput, error rate, expected vs
reachable nodes, readiness, replica lag in events/seconds, and leader-only live record
counts. The readiness gauge reflects the existing coordinator registration check or
local SQLite accessibility; it does not prove live quorum availability. `up` is the
scrape health signal. Record counts exclude tombstones, not the future M5 ownership
filter. Counting records on each scrape is appropriate for this small lab, but adds
SQLite read overhead; measure this with the final benchmark.

The leader writes `created_at` for new log events and provides an optional `telemetry`
field in replication log pages. The follower publishes backlog after the page is
committed locally. The age is calculated on the leader (no cross-host clock
subtraction), sampled at the last successful poll; it is not time since the poll.
A failed poll or a sample older than 5 seconds produces NaN (unknown); a stopped
follower has `up=0` and no fresh lag series. M3 events have NULL creation timestamps,
so an old unapplied event can have known event count but unknown age. Existing
records, offsets and event ordering are preserved. A healthy idle follower has zero lag.

The 24-hour SLI panels use a separate eligible histogram: matched CRUD 2xx, semantic
404/409 and 5xx; validation and other 4xx are excluded. Availability is non-5xx /
eligible observations; latency is the <=0.5s bucket / eligible observations. These
are observed server-side ratios, not external uptime; insufficient data yields NaN.
Use request counts and scrape coverage alongside these ratios. Thresholds are initial
99% objectives, not guarantees or benchmark results.

Verify: generate CRUD traffic as above; open the dashboard and select Last 5 minutes.
Expect seven reachable targets, two leader record-count series, four follower lag
series, and zero lag when caught up. Stop one follower (`docker compose stop
shard-1-follower-1`); its expected target remains visible with `up=0` and lag unknown.
Start it again (`docker compose start shard-1-follower-1`) and confirm recovery. With
R=3, reads for that replica set may return 503 during the outage; do not treat that as
an observability failure. Alerts and alert delivery are the next task (M4 1.4).

### Alerts and Alertmanager (Task 1.4)

Prometheus evaluates `monitoring/rules/alerts.yml` every five seconds and sends
firing and resolved alerts to Alertmanager. Both Compose configurations include
Alertmanager; its UI/API are bound to host loopback port 9093. The `local` receiver
has no external notification integration (optional M4 operational automation is
not implemented here). View active alerts in Alertmanager, and pending/firing
rules in Prometheus. Resolved alerts disappear from the active Alertmanager list.

| Alert | Condition | Hold time |
| --- | --- | --- |
| NodeDown | Expected static target `up == 0` | 15 s |
| HighLatency | Per-node CRUD p99 > 0.5 s with >= 20 estimated observations in 1 min; target reachable | 30 s |
| ReplicationLag | Reachable follower, valid telemetry, oldest pending event > 5 s | 15 s |
| ReplicationTelemetryMissing | Expected follower is down or lacks valid telemetry | 15 s |

Thresholds follow ADR-013; low sample counts suppress high-latency alerts. Lag
alerts require valid telemetry, and a down follower also raises the missing-data
alert rather than reporting zero lag. Static expected targets are retained even
when a container stops; M5 must maintain the inventory during scaling.

```bash
docker compose up -d
docker compose restart prometheus
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose exec -T -w /etc/prometheus/rules prometheus promtool test rules alerts.test.yml
docker compose exec -T alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
```

Open `http://127.0.0.1:9090/alerts` and `http://127.0.0.1:9093`. From a healthy
baseline, record UTC time, stop one follower, observe pending and firing, then
start the follower and record when the alert resolves:

```bash
date -u +%FT%TZ
docker compose stop shard-1-follower-1

curl -fsS http://127.0.0.1:9090/api/v1/alerts
curl -fsS http://127.0.0.1:9093/api/v2/alerts
date -u +%FT%TZ
docker compose start shard-1-follower-1
```

Detection depends on scrape/evaluation intervals, timeouts and notification
scheduling; 15 seconds is the rule hold time, not an end-to-end guarantee.
The promtool tests use synthetic metric samples for sustained high latency, low
volume, healthy latency, idle traffic, valid lag, invalid/missing telemetry and
node failure/recovery. Actual high-latency and sustained-lag measurements under
load are separate from those deterministic rule tests; no synthetic metrics are
injected into the running application.

### Timestamp versioning (Task 2.1)

Record states and ordered replication events now retain `timestamp_ns` (UTC epoch
nanoseconds), `origin` (stable logical shard ID) and `timestamp_legacy`. The leader
assigns `max(time.time_ns(), previous_key_timestamp + 1)` inside the same SQLite
transaction as the record and log append. Deletes retain the timestamp as a tombstone.
Integer `version` and log `sequence` retain their M3 meanings. Followers and read repair
preserve the original metadata rather than generating new timestamps.

Existing databases are upgraded in place. Legacy rows and events use their old
integer version as a synthetic timestamp, marked `timestamp_legacy=true`, and their
logical shard as origin. This is not a historical UTC timestamp. Offsets, values,
log sequence and M4 `created_at` (lag telemetry) are preserved. Keep the existing
volumes and upgrade all replicas and the coordinator together (mixed M3/M4 internal
wire formats are not supported). Back up the volumes before upgrading real data.

At this intermediate step, winner selection still uses M3 integer ordering; the
shared timestamp/origin LWW comparator is the next task (2.2). The public CRUD JSON
is unchanged. Quorum reads now include `X-Record-Timestamp-Ns` and
`X-Record-Timestamp-Legacy` alongside `X-Record-Version`.

Verify with `python -m pytest -q tests/test_timestamp_versioning.py` and the full
suite, then rebuild with `docker compose up --build -d --force-recreate` (do not
remove volumes). Create, update and read a fresh record through the coordinator:
the two quorum read responses should report increasing version and timestamp
headers. The tests also verify clock regression, concurrent writes, legacy migration,
follower replay, read repair, and invalid metadata rejection.

### Last-Write-Wins (LWW)

Read quorum selection, follower read repair and replication apply use the
same `(timestamp_ns, origin)` lexicographic order (ADR-015). The per-key
integer version is retained as metadata; the replication sequence remains the
contiguous durable log offset. Missing state sorts before committed versions.
Equal timestamp/origin with different record metadata or payload is rejected
as corruption (HTTP 502 on quorum reads; HTTP 409 on the repair endpoint).
Tombstones participate in the same comparison, so stale replay cannot restore
an older value. A legitimate newer CREATE can supersede a tombstone.

The follower commits a SHA-256 receipt for each newly consumed sequence in the
same transaction as its record and offset. Repeating that sequence with the
same event is idempotent; a changed event is rejected even after restart.
Older offsets from before this upgrade have no reconstructable receipts; they
are never reapplied, and a conflict with the current version identity is still
rejected. Receipts are retained for this teaching implementation; production
retention/compaction would need a separate policy.

Read repair remains follower-only: an unexpected newer follower state may win
a quorum read, but the coordinator does not overwrite the leader outside its
ordered write path. M5 will need a controlled import/migration mechanism.
LWW is not causal ordering, multi-leader consensus, or a substitute for clock
synchronisation. All replicas must run the same version of the code.

Run the deterministic conflict tests and the complete regression suite:

```sh
python -m pytest -q tests/test_lww.py
python -m pytest -q
```

The tests cover cross-origin ties, higher counters with older timestamps,
read repair, corrupted equal identities, transactional offset rollback,
receipt persistence, and tombstone replay. They use isolated SQLite databases
and mocked quorum HTTP requests; they do not modify the running cluster.

### Local MCP record tools

The MCP server is a separate local Python process launched by a trusted stdio
client, not a network service or an LLM. It wraps the existing coordinator API
(default quorum reads). Install its dependencies in the local virtualenv:

```bash
python -m pip install -r requirements-dev.txt -r requirements-mcp.txt
python -m pytest -q
```

Start the existing Compose stack, then provision a disposable table (the
coordinator's in-memory table catalogue needs re-registration after restart):

```bash
curl -i -X POST http://127.0.0.1:8080/tables \
  -H 'Content-Type: application/json' \
  -d '{"name":"m4_mcp_demo","partition_key":"id"}'
```

A 409 means the table is already registered. Generate the Claude Desktop config
fragment from the active virtualenv:

```bash
python scripts/mcp_claude_config.py --create --delete
```

Merge the `cloud-capstone` entry into `mcpServers` in
`~/Library/Application Support/Claude/claude_desktop_config.json` (do not overwrite
other servers). Restart Claude Desktop fully. Confirm four tools are discovered:
`EXISTS(table,key)`, `CREATE(table,key,value)`, `READ(table,key)`, `DELETE(table,key)`.
Ask the client to operate on `m4_mcp_demo` only, using a fresh key: check absence,
create, read, check existence, delete and check absence. Capture actual client
output. A duplicate CREATE returns conflict. Then remove `DELETE` from
`CAPSTONE_MCP_SCOPES` in the config, fully restart the client, and demonstrate a
permission denial. Also try READ on a table outside the allowlist.

Defaults: only EXISTS and READ, allowlist `m4_mcp_demo`, local HTTP coordinator.
CREATE and DELETE are individually enabled at launch and restricted to allowlisted
`m4_mcp_` tables. Table/key identifiers are 1–128 safe ASCII characters; CREATE
values are JSON objects capped at 16 KiB. Errors are controlled MCP tool errors;
network errors during a mutation do not guarantee it was not applied. No automatic
retries or arbitrary URLs. Returned record data may contain prompt injection;
server-side checks apply to each call but cannot distinguish malicious model intent
within an already granted scope. Only enable delete for disposable demo data.

Local stdio trusts the OS account/launcher, not a remote identity. The existing
coordinator REST API is not protected by these MCP permissions; keep it in a trusted
network (do not publish it for the MCP demo). No AWS deployment or paid model API
is needed for this local MCP server. Claude Desktop or another independent client
is still required for the defence; pytest alone is not the demonstration.

## Milestone 5 — Health checks and deployed build identity

The coordinator and every storage replica expose `GET /health`, `GET /ready`
and `GET /version`. Liveness checks whether the process responds. Coordinator
readiness retains the M3 initial registration gate (`EXPECTED_SHARDS`); it
returns 503 until all configured groups are registered. Replica readiness is
local SQLite readability, not a write test, replication freshness or quorum
availability. Prometheus `up`, lag and CRUD error metrics remain independent.
`/replica-sets` reports registered groups separately from `active_shards`, which
only lists complete groups once the registration gate is satisfied. This is a
registration-based view, not live membership; dynamic activation is a separate
rebalancing task. The legacy unconfigured local coordinator mode is unchanged.

`/version` returns `service`, `build_version` and `build_status`; replicas also
return shard ID, replica ID and role. A full 40-character Git SHA is embedded in
the image through the `BUILD_REVISION` build argument. Missing or non-SHA values
report `unknown`; the API version is not used as a deployed build identifier.
This is source-revision metadata, not a cryptographic attestation or image digest.
For a meaningful local build identity, commit changes first and build from a clean
working tree:

```bash
git status --short
BUILD_REVISION="$(git rev-parse HEAD)" docker compose up --build -d --force-recreate
curl -fsS http://localhost:8080/health
curl -fsS http://localhost:8080/ready
curl -fsS http://localhost:8080/version
docker compose exec -T coordinator python - "$(git rev-parse HEAD)" < scripts/verify_m5_actuators.py
```

The verification script checks all registered members directly on the Compose
network. The existing AWS bootstrap forwards `CodeRevision` into the build;
use a full commit SHA (as CI does), not a mutable branch, for a known identity.
The AWS deployment itself is verified separately. No volumes need to be removed.
The `/version` response is intentionally limited to build and node identity,
and never contains credentials, environment dumps or filesystem paths.

## Milestone 5 — Staged shard registration (Step 09)

Local Compose explicitly admits `shard-3` through `STAGED_SHARDS`; its three
services are opt-in via the `scale` profile. Unknown shard IDs and unexpected
staged replica identities/URLs are rejected. Duplicate registrations are
idempotent. The fixed initial topology is unchanged; registration of a staged
leader does not change the active hash ring or the initial readiness gate.
`GET /shards/candidate/shard-3` returns `pending` until all three expected members
respond with matching `/health` identities and successful `/ready` checks.
Once eligible, the preview ring contains 300 virtual positions, while the
active ring still has 200. Eligibility is a snapshot of local readiness, not
replication freshness or durable migration completion. The preview never
publishes the ring or redirects any public CRUD. `GET /replica-sets` reports
registered groups (including pending ones) separately from active groups.

After deploying this patch with the usual two-shard build, create a test table
and record, then start just the new services without recreating the coordinator:

```bash
docker compose --profile scale up -d --no-deps shard-3 shard-3-follower-1 shard-3-follower-2
curl -fsS http://localhost:8080/shards/candidate/shard-3
curl -fsS http://localhost:8080/replica-sets
```

Repeat the candidate query after startup if the group is still pending.
Read the existing record again: ownership has not changed. Stop a staged
follower to confirm the preview returns pending while the initial two groups
remain ready; restart it to recover eligibility. There is intentionally no
activation endpoint yet: safe migration, durable topology and table metadata,
atomic cutover, cleanup, scale-in, dynamic scrape targets and AWS provisioning
belong to subsequent steps. Until then registration is in memory and a
coordinator restart requires re-registration; Prometheus still monitors the
original seven nodes. The fixed DNS allowlist is not authentication; use a
trusted network, and never expose the registration API to untrusted clients.

### M5 — migration storage primitives (Step 10a)

This stage does not activate a new ring or migrate production data. Leaders expose
`GET /internal/migration/scan` with bounded keyset pagination (`after_table`,
`after_key`, `limit`) including tombstones, and `POST /internal/migration/import`
with `{ "table": "...", "state": { ... replica state ... } }`. Both require
`X-Migration-Token` matching the non-empty `MIGRATION_TOKEN` environment variable;
without a configured token both endpoints deny access. Local Compose passes the
variable to leaders. Do not commit or expose the token. AWS migration credentials
and orchestration will be configured separately. This protects the new endpoints,
not the pre-existing internal REST API.

An import preserves the incoming timestamp, origin, legacy marker and counter,
uses the same LWW comparator as replication and appends a destination-local log
sequence in the same SQLite transaction. A stale or repeated import is a no-op;
conflicting identical identities fail. Every successful import response waits for
both followers to acknowledge at least the returned sequence (W=3, independently
of the normal write quorum). A timeout may leave a durable local import; retrying
waits for replication again. Final migration verification must compare states on
all destination replicas before publishing the new ring. Pages are not a global
snapshot; the coordinator must capture/replay source log watermarks in the next
stage. Source records remain untouched.

The old unique `(table_name, record_key, version)` constraint on the events table
is removed transactionally during startup because integer counters can collide
across origins; log sequence numbers and follower offsets are preserved. This
schema upgrade is intended for the existing capstone schema and is not a rolling
mixed-version upgrade. Keep volumes and back up important data before upgrading.

Run `python -m pytest tests/test_migration_storage.py -v` to exercise scans,
metadata preservation, tombstones, idempotency, atomicity and access control.

### M5 — Persistent coordinator topology (step 10b)

`COORDINATOR_DB_PATH=/data/coordinator.sqlite3` enables the durable catalogue,
registered replica identities and ring generation on the `coordinator-data`
volume in both Compose configurations. The initial configured groups seed a
fresh database; a saved generation takes precedence on restart. An incompatible
configured shard allowlist fails startup rather than silently reverting routing.
The coordinator remains single-process; this is not a replicated control plane.

`GET /shards/topology` reports the active generation, membership and latest
migration state. `GET /replica-sets` includes `ring_generation`. The SQLite
transaction changes the generation and migration status together. A copying job
found on startup is marked aborted, retaining its progress for diagnosis and
leaving the source ring authoritative. A later worker will retry from scratch.
There is no migration-start or commit HTTP endpoint in this step. The internal
commit method must only be called by the future fenced, verified worker.

Replica registrations are restored as known identities, not as evidence that
nodes are healthy now. `/ready` still checks registration completeness; actual
replica health and quorum success are separate. All new table definitions are
persisted before acknowledgement; old definitions lost before this upgrade cannot
be recovered automatically from record keys (the original partition key is not
stored on shards). Re-register an old table with its original partition key if
needed. No shard data is removed by this upgrade.

Verify locally with `pytest tests/test_persistent_topology.py -v`. With the
scale profile running and the migration token still exported, create a fresh
table and record, restart only the coordinator (`docker compose --profile scale
restart coordinator`), then repeat the record read and inspect `/shards/topology`.
Do not remove volumes. The active generation stays at 1 in this step.

### M5 — online seed copy and bounded replay (Step 10c.1)

With local Compose `scale` profile and the same non-empty `MIGRATION_TOKEN`
exported for coordinator and all leaders, start a seed copy:

```bash
curl -fsS -X POST http://localhost:8080/shards/migrations \
  -H "X-Migration-Token: $MIGRATION_TOKEN" \
  -H 'Content-Type: application/json' -d '{"shard_id":"shard-3"}'
curl -fsS http://localhost:8080/shards/topology | python -m json.tool
```

The authenticated start returns 202; a single background worker captures source
log watermarks before scanning, copies only keys whose authoritative owner
changes (including tombstones), then replays the contiguous log up to a fixed
post-scan watermark per source. Imports preserve version identity and require
all three destination replicas to acknowledge. Progress counts transfers,
including idempotent retries, not unique records. The active ring never changes
in this step; the final status `prepared` means a seed copy and bounded replay,
**not** readiness for cutover. Writes after the replay target may not yet be on
shard-3. A failed job is aborted; a restart aborts copying/prepared jobs and a
new run can repeat the idempotent copy. No source data is deleted. The worker
has a 15-minute total deadline and uses local Compose leader identities only.

For a fresh demo table containing `record-1` through `record-40` (a moved key
may be deleted through the public API before the copy), stop demo writes before
starting the copy, then verify once status is `prepared`:

```bash
docker compose exec -T coordinator python - "$TABLE" 40 < scripts/verify_m5_seed_copy.py
```

The script compares source state with all destination replicas for moved keys,
checks unchanged keys are absent from the fresh destination table, and checks
public API responses. Tests also simulate changes during scan, a failed durable
import and a replication log gap. Actual concurrent writes after the bounded
replay target, destination-ahead conflict checks, final fencing and atomic ring
activation are the next step (10c.2). The token is a local shared secret, not
full internal API authentication; do not expose internal ports or publish it.
AWS integration is not implemented by this patch.

### M5 — final replay, atomic cutover and scale-in (Steps 10c.2 / 10d)

**Local Compose only at this stage.** Keep the existing data volumes and export
one non-empty `MIGRATION_TOKEN` for the coordinator and all leaders. Rebuild all
application containers together; do not mix versions. The normal client write
API is unchanged, but coordinator-to-leader writes carry the token and current
ring generation. A durable SQLite generation fence serializes with the local
mutation transaction, including a request that timed out at the coordinator.
Only one coordinator process is supported. A stale generation is rejected;
internal writes with a configured migration token require that secret.

A seed copy remains `prepared` until the operator calls
`POST /shards/migrations/{id}/finalize` with `X-Migration-Token`. The coordinator
closes its write gate (new writes get 503/Retry-After), drains in-flight writes,
and advances each participating leader's generation fence atomically in SQLite.
Reads continue on the old ring. The worker captures final log watermarks,
replays remaining events, compares each changed-owner record/tombstone against
all three destination replicas, and checks candidate readiness. Only then does
it atomically commit the generation in SQLite and publish the new routing ring.
The finalization deadline is 120 seconds; `write_fence_ms_before_commit` measures
elapsed gate time to just before the final durable commit (not end-to-end client
latency). No claim of zero write interruption. The verification scan adds work
under the fence and is intentionally conservative for a small teaching cluster.

Scale-in uses the same start endpoint with `{"shard_id":"shard-3","action":"remove"}`.
It migrates the departing group's owned records/tombstones, leaving at least
shard-1 and shard-2. Only after the migration is `committed` and shard-3 is absent
from `active_shards` may its containers be stopped. Retain its volumes: old
copies are not removed, and a later add reconciles them under LWW. The replica
registry can retain nine known identities even with only six active replicas.
If a new or restored shard has an incompatible persisted generation, cutover
fails closed; do not reset an authoritative volume. There is no automatic
physical cleanup, online disk replacement or multi-coordinator consensus.

If a coordinator restarts after Step 10c.1 with a prepared job, that job is marked
`aborted`; repeat the seed copy using a fresh migration ID. If a finalizing job
fails or is interrupted, the source generation remains authoritative. The worker
attempts to roll back all fences; `fences_restored: true` confirms recovery. If
not restored, bring all participating groups up, then call
`POST /shards/migrations/{id}/recover` with the same token. Only retry a migration
after recovery. Cancelled fence IDs prevent delayed requests from re-fencing
leaders. A committed job cannot be recovered/rolled back using that endpoint.

Run the full demonstration (starts with two active groups, all nine replicas up,
R=3, no concurrent external clients; creates a fresh demo table):

```bash
python -m pytest tests/test_migration_cutover.py -v
# after commit and with MIGRATION_TOKEN exported:
BUILD_REVISION="$(git rev-parse HEAD)" WRITE_QUORUM=1 READ_QUORUM=3 \
  docker compose --profile scale up --build -d --force-recreate
docker compose exec -T coordinator python - < scripts/demo_m5_rebalance.py
```

The script checks all demo keys and their quorum owner before/after each cutover,
updates/deletes/creates moving keys after seed preparation, writes to shard-3
after activation, repeats the reverse migration, and prints actual logical and
physical distributions. It expects two generations to be committed. A failed
script does not stop or erase storage; inspect `/shards/topology` before retrying.
After the full successful cycle:

```bash
docker compose --profile scale stop shard-3 shard-3-follower-1 shard-3-follower-2
curl -fsS http://localhost:8080/shards/topology | python -m json.tool
```

`GET /shards/distribution?table=...` (token required) scans active leaders and
counts only live keys owned under the current ring, with tombstones and physical
copies separately. It is a non-atomic scan; quiesce external writes for exact
comparisons. Prometheus HTTP service discovery refreshes the active expected
replica targets every 5 seconds, including unavailable active nodes so NodeDown
still works. Pending groups are checked by the candidate endpoint, not alerted
as active targets. Local Compose enables a coordinator distribution sample every
30 seconds via `DISTRIBUTION_SAMPLE_INTERVAL`; use 0 to disable for benchmarks.
It scans full active leaders (including old tables) and skips active migrations.
The Grafana logical distribution panel uses `capstone_shard_owned_live_records`;
missing or expired samples and samples from an older generation are omitted.
The physical copies panel deliberately includes retained non-owner copies. The
sampling overhead and write fence cost should be considered in benchmarks.

The shared token and fixed Compose identities are demonstration controls, not a
complete authenticated data plane. AWS scale profile, provisioning and security
integration remain future work. Existing AWS two-shard mode is not enabled for
migration by this patch.

### Milestone 5: latency-driven autoscaling and Ops Agent

See [the local autoscaling and Ops Agent runbook](docs/runbooks/m5-autoscaling-ops.md)
for production defaults, opt-in host-side execution, real traffic smoke tests,
model-backed read-only advice, and current validation limitations.
