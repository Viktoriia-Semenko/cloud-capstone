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

M4 adds observability, timestamp-based conflict resolution and a scoped MCP interface to the replicated store. The monitoring stack has been verified locally and on the M5 AWS deployment; the MCP tools were demonstrated locally using Claude Desktop.

## 1. Metrics and dashboards

The coordinator and each replica expose Prometheus metrics on a separate internal listener (`METRICS_PORT=9100`). Prometheus scrapes every five seconds. Grafana is provisioned automatically from `monitoring/grafana/` and queries Prometheus. The main dashboard shows:

| Signal | Purpose |
| --- | --- |
| CRUD p50, p95, p99 | Typical and tail latency, separately for coordinator and replicas |
| CRUD request throughput | Client-facing rate at the coordinator and internal traffic at replicas |
| Server/client error rates | Distinguish service failures (5xx) from client outcomes |
| Expected, reachable and unavailable nodes | Detect missing active members and inspect readiness |
| Replication lag (events and seconds) | Observe follower progress and stale/missing telemetry |
| Logical live keys and physical copies | Observe ownership balance, retained copies and migration effects |
| Availability and latency SLIs | Evaluate initial service objectives over the observed 24-hour window |

The main metric families are `capstone_http_requests_total`, `capstone_http_server_errors_total`, `capstone_http_request_duration_seconds`, replication lag/validity gauges and `capstone_shard_owned_live_records`. Labels use bounded route templates and configured identities rather than raw keys, values or trace IDs. The `crud` traffic category separates data operations from health, registration, replication and administrative traffic. Shard throughput is not added to coordinator throughput: internal fan-out is not additional client work.

The initial SLOs for W=1/R=3 are 99% of eligible CRUD requests avoiding server-side 5xx and 99% completing within 500 ms at the coordinator, measured over an observed 24-hour window. Semantic 404/409 responses are eligible outcomes; validation and other client errors are excluded. These are server-side objectives, not an external uptime guarantee. No observations or stale samples mean unknown, not success. The follower's replication age is calculated by the leader for its oldest unapplied event, avoiding cross-host clock subtraction; missing/expired telemetry is not interpreted as zero lag.

See [ADR-012](docs/adr/ADR-012-observability-metrics.md) and [ADR-013](docs/adr/ADR-013-service-level-objectives.md).

### Dashboard evidence

The AWS dashboard displayed live coordinator and replica traffic, latency and health. The initial two-shard cluster had seven reachable targets; the three-shard topology had ten. A stopped follower was detected as unavailable and its restart restored the cluster to seven reachable targets in the two-shard test.

*Evidence to insert — Grafana dashboard under load: latency, throughput, SLIs and cluster health.*

![alt text](<Screenshot 2026-12-09 at 19.26.26.png>)

*Evidence to insert — Grafana showing one unavailable follower during the controlled failure.*

![alt text](<Screenshot 2026-12-09 at 19.26.43.png>)

## 2. Structured logs and request correlation

Coordinator and replica request logs are single-line JSON with UTC timestamp, level, event, service, shard/replica identity, route template, HTTP method, status, duration and `trace_id`. An accepted `X-Trace-ID` is a non-zero 32-character lowercase hexadecimal identifier; absent or invalid IDs are replaced. The response returns the trace ID and the internal HTTP client propagates it through quorum reads, writes and repair. Follower polling has its own trace context. Request payloads, keys and secrets are excluded from application logs. This is correlation, not complete distributed span tracing.

Verify on a running local cluster with a disposable table:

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

## 3. Alerting and controlled recovery

Prometheus evaluates [alert rules](monitoring/rules/alerts.yml) every five seconds and sends alerts to Alertmanager. The local receiver is used; external notification integrations and optional incident-ticket automation are not implemented.

| Alert | Trigger | Hold time |
| --- | --- | ---: |
| `NodeDown` | Expected scrape target is unreachable | 15 s |
| `HighLatency` | Reachable node CRUD p99 > 500 ms, at least 20 estimated observations in 1 minute | 30 s |
| `ReplicationLag` | Valid follower telemetry, oldest unapplied event > 5 s | 15 s |
| `ReplicationTelemetryMissing` | Expected follower down or telemetry unavailable/invalid | 15 s |

Prometheus retains expected active targets even when unavailable. A staged shard is not an active target until committed. Alert detection takes additional scrape/evaluation time; the configured hold time is not an exact end-to-end detection measurement.

On a healthy two-shard cluster, without a concurrent migration:

```bash
docker compose --profile scale stop shard-1-follower-1
# Observe the dashboard, Prometheus /targets and /alerts, and Alertmanager.
docker compose --profile scale start shard-1-follower-1
# Confirm seven healthy targets and resolved alerts after telemetry refreshes.
```

The controlled stop/restart was verified in AWS. HighLatency also fired during the read-load autoscaling demonstration and resolved after the load decreased. With strict R=3, a follower outage can cause affected quorum reads to fail; detecting a failed node does not imply uninterrupted reads. ReplicationLag and missing-telemetry handling were tested locally. Do not stop a replica during a benchmark or active migration.

*Evidence to insert — Prometheus targets and firing NodeDown alert or Alertmanager.*

<!-- ![Prometheus NodeDown](docs/screenshots/m4-prometheus-node-down.png) -->

*Evidence to insert — recovered cluster / resolved alerts.*

<!-- ![Recovered monitoring targets](docs/screenshots/m4-recovered-targets.png) -->

## 4. Timestamp versioning and Last-Write-Wins (LWW)

Records and replication events carry a UTC nanosecond timestamp and stable origin identity. The leader allocates a per-key timestamp as the maximum of local wall time and the previous key timestamp plus one. Versions are compared lexicographically by `(timestamp, origin)` in reads, repair and replica application; identical metadata with different payloads is rejected as corruption. Tombstones participate in the comparison and migration preserves their metadata. Legacy M3 integer versions are upgraded deterministically, not treated as historical wall-clock measurements.

The per-key version counter and ordered replication offset remain distinct from the timestamp. LWW is deterministic, but may discard concurrent updates or select an unintended winner under clock skew. It does not provide vector-clock causality, global ordering or multi-leader consensus. See [ADR-015](docs/adr/ADR-015-timestamp-lww.md).

## 5. MCP server

The `capstone_mcp/` server is a separate local stdio process, not an LLM or a public network service. It wraps the coordinator API and exposes `EXISTS(table,key)`, `CREATE(table,key,value)`, `READ(table,key)` and `DELETE(table,key)`, with input validation and controlled tool errors. The default policy allows only EXISTS/READ on `m4_mcp_demo`; CREATE and DELETE require explicit scopes and are restricted to allowlisted `m4_mcp_` demo tables. Identifiers are validated, values are JSON objects limited to 16 KiB, and the client does not receive arbitrary URL or migration tools.

To reproduce the Claude Desktop demonstration on a **local** cluster:

```bash
python -m pip install -r requirements-dev.txt -r requirements-mcp.txt
curl -i -X POST http://127.0.0.1:8080/tables \
  -H 'Content-Type: application/json' \
  -d '{"name":"m4_mcp_demo","partition_key":"id"}'
python scripts/mcp_claude_config.py --create --delete
```

Merge the printed `cloud-capstone` entry into `mcpServers` in `~/Library/Application Support/Claude/claude_desktop_config.json`, preserving other servers, then fully restart Claude Desktop. With a fresh key in the demo table, check absence, create, read, check existence, delete and check absence. Remove DELETE from `CAPSTONE_MCP_SCOPES` and restart to verify denial; also test an out-of-allowlist table. A duplicate table registration returns 409.

MCP controls apply per tool call, not to direct REST access. The local stdio launcher is trusted; these controls are not remote user authentication or an OS sandbox. Stored record values are untrusted data and may contain prompt injection. Scoped permissions limit the impact but cannot guarantee that an allowed mutation reflects legitimate intent. Enable write/delete only for disposable data. See [ADR-014](docs/adr/ADR-014-mcp-agent-boundaries.md).

*Evidence to insert — Claude Desktop tool discovery and successful record lifecycle.*

<!-- ![Claude Desktop MCP demonstration](docs/screenshots/m4-mcp-claude.png) -->

*Evidence to insert — denied tool call after restricting permissions.*

<!-- ![MCP permission denial](docs/screenshots/m4-mcp-denied.png) -->

# Milestone 5 — Preparing for production

M5 adds persistent topology, verified online rebalancing, latency-driven logical autoscaling, a read-only AI Ops Agent and an isolated AWS deployment. It is a production-readiness exercise within the AWS Academy constraints, not a claim of production-grade availability.

## 1. Final architecture

```mermaid
flowchart TD
    Client[REST client / YCSB] --> C[Coordinator: API, consistent hash ring, quorum, persistent topology]
    MCP[Local MCP client / stdio server] --> C
    C --> L1[Shard 1 leader]
    C --> L2[Shard 2 leader]
    C --> L3[Shard 3 leader: staged / active]
    L1 --> F1[Two followers]
    L2 --> F2[Two followers]
    L3 --> F3[Two followers]
    C -. quorum reads .-> F1
    C -. quorum reads .-> F2
    C -. quorum reads .-> F3
    P[Prometheus] -. scrapes active nodes .-> C
    P -. scrapes replicas .-> L1
    P -. scrapes replicas .-> L2
    P -. scrapes replicas .-> L3
    P -. scrapes replicas .-> F1
    P -. scrapes replicas .-> F2
    P -. scrapes replicas .-> F3
    P --> G[Grafana]
    P --> A[Alertmanager]
    P --> O[Deterministic host autoscaler]
    O --> C
    O --> D[Docker Compose: start / stop staged group]
    D --> L3
    P --> AI[Read-only Ops adviser]
    A --> AI
    C --> AI
    AI --> R[Validated action recommendation]
```

- The default strict quorum is N=3, W=1, R=3 (`R + W > N`). Normal writes are durably acknowledged by the leader; strict reads compare the configured number of replica versions. Replicas persist independent SQLite databases and follower offsets.
- The coordinator persists its table catalogue, active ring generation and migration state. Registration and active membership are separate. A third replica set may be registered and ready without owning any keys.
- AWS runs one coordinator, two or three logical replica sets, Prometheus, Grafana and Alertmanager on one EC2 instance. All storage is on that host. The third group is initially stopped; the host controller starts or stops it only through the verified workflow.
- The adviser can run on a MacBook using AWS telemetry over SSH and local Ollama inference. It has no mutation tools or migration credentials. The deterministic controller runs on the EC2 host, not on the MacBook.

## 2. Health, readiness and build identity

`GET /health`, `GET /ready` and `GET /version` are implemented on the coordinator and all replicas. Health is process liveness. Readiness checks registration/topology at the coordinator and local SQLite accessibility at replicas; it does not prove live quorum or fresh replication. The `/version` response reports the full source revision embedded via `BUILD_REVISION` and node identity, not a cryptographic attestation. A missing/invalid revision reports `unknown`.

`GET /quorum`, `/replica-sets`, `/shards/topology` and `/shards/candidate/shard-3` provide configuration, membership, migration and candidate evidence. Prometheus independently reports active-node scrape health. A fresh two-shard deployment has seven application nodes; an activated third shard increases that to ten.

## 3. Background migration and atomic ring cutover

The coordinator uses consistent hashing and durable topology generations to change key ownership. A candidate group must have its expected leader and followers ready. A background job scans active leaders, copies only changed-owner records and tombstones, then replays ordered log events to recorded watermarks. Reads continue on the old ring while the copy is in progress.

At finalisation, the coordinator closes the write gate, drains in-flight writes and advances durable leader generation fences. New writes may receive 503 with Retry-After. The worker replays final events and verifies changed-owner data on all three destination replicas before atomically committing the new generation and publishing the new ring. The finalisation deadline is 120 seconds. Failed/incomplete operations must be inspected and fences recovered before retrying. On scale-in, the same algorithm moves departing ownership to surviving shards; only after commit may the inactive group be stopped. Retained physical copies are not automatically deleted.

Authenticated migration endpoints use `X-Migration-Token`; do not expose the token in public HTTP requests, screenshots or logs. The distribution endpoint counts logical ownership separately from physical copies, using a non-atomic scan. See [ADR-017](docs/adr/ADR-017-shard-rebalancing.md) and the [migration implementation](coordinator/migration.py).

The local round-trip demo verifies a two-to-three-to-two cycle and records/tombstones before and after cutover. On a **local disposable demo cluster** with a consistent non-empty migration token, two active shards, no concurrent clients and all candidate replicas started:

```bash
docker compose --profile scale up --build -d
docker compose exec -T coordinator python - < scripts/demo_m5_rebalance.py
```

Inspect `/shards/topology` before stopping the inactive third group; do not remove authoritative volumes or interrupt an in-progress migration. This is not a command to run against the final AWS topology without checking it first.

## 4. p99-driven autoscaling

The deterministic controller (`ops/controller.py`) uses coordinator CRUD p99 over a rolling one-minute window. CPU does not trigger scaling. It requires fresh, healthy telemetry, at least 20 estimated observations, applicable capacity checks and no active/unrecovered migration. Missing samples reset eligibility. Cooldown and separate thresholds prevent immediate oscillation.

| Setting | Default policy | AWS demonstration |
| --- | ---: | ---: |
| Scale-up p99 threshold | > 500 ms | > 180 ms |
| Scale-up sustained window | 30 s | 15 s |
| Scale-down p99 threshold | < 250 ms | < 150 ms |
| Scale-down sustained window | 300 s | 30 s |
| Cooldown | 120 s | 20 s |
| Polling interval | 5 s | 5 s |
| Minimum estimated observations | 20 | 20 |
| Logical shards | 2–3 | 2–3 |

The shorter demonstration settings were chosen for the lab test and are not validated production thresholds. The executor is dry-run by default; apply mode requires `--confirm-capacity` and the deployment's `MIGRATION_TOKEN`. A single controller uses the fixed third Compose group. Capacity confirmation is an operator attestation with coarse resource checks, not an EC2 Auto Scaling Group. See [ADR-016](docs/adr/ADR-016-latency-autoscaling.md) and the [autoscaling runbook](docs/runbooks/m5-autoscaling-ops.md).

### Observed AWS read-load demonstration

| Metric | Scale-out | Scale-in |
| --- | ---: | ---: |
| Coordinator p99 at decision | 937.41 ms | 78.87 ms |
| Sustained duration | 15.81 s | 30.28 s |
| Decision to completion | 28.56 s | 3.51 s |
| Logical shards | 2 → 3 | 3 → 2 |
| Committed generation | 2 | 3 |

A 300-second, 16-thread read workload produced 12,450 successful requests; 3,714 were served by shard-3. A 240-second, one-thread reduced workload produced 737 successful requests, including 91 served by shard-3 before its removal. The final 80 logical records were distributed 26/25/29 after scale-out and 32/48 after scale-in. The exact pre-scale-out distribution of all 80 records was not captured; the initial sample contained 40 records. Prometheus showed ten reachable targets after activation. This is a complete automatic scaling demonstration, **not YCSB**.

![Observed read workload autoscaling](docs/figures/m5-read-autoscaling.svg)

*Evidence to insert — Grafana with three active logical shards and key distribution after scale-out.*

![alt text](<scale out.png>)

*Evidence to insert — Prometheus showing 10/10 UP targets.*

![alt text](<Prometheus 10:10.png>)

*Evidence to insert — controller output showing committed scale-up and scale-down.*

<!-- ![Automatic scale cycle](docs/screenshots/m5-autoscaler-cycle.png) -->

## 5. AI Ops Agent

The adviser (`ops/adviser.py`) consumes allowlisted telemetry, alert names, active topology, ownership counts, policy and operator capacity confirmation. It proposes `scale_up`, `scale_down`, `rebalance` or `no_action` with evidence references, rationale and preconditions. It validates the model's output, rechecks health/topology after inference and labels deterministic fallback separately. A recommendation is not an execution command. The adviser has no Docker adapter or mutation API calls and should run without the migration token. The optional human-approved execution loop is not implemented.

AWS verification used local Ollama `qwen2.5:0.5b`. The observed generation was 3 with two active shards, p99 208.50 ms, approximately 814.91 estimated observations, healthy/fresh telemetry and no active alerts. With a 180 ms high threshold sustained for 15 seconds, both deterministic policy and validated LLM proposal selected `scale_up`. The output recorded `source=ollama`, `model_error=null` and `advisory_only=true`. The adviser emitted mandatory capacity, health and migration checks; it did not change topology. The explanation was generic and its evidence list omitted the numeric p99; valid schema and policy agreement do not guarantee factual completeness. See [ADR-018](docs/adr/ADR-018-ops-agent-autonomy.md).

*Evidence to insert — terminal output showing Ollama proposal and mandatory preconditions (no credentials).*

![alt text](<scale-up deploy ollama.png>)

## 6. AWS deployment and CI/CD

The final verified application revision on 10 December 2026 was `292489868ac8264a3fe7686c7d1379c86a6abb21`. This identifies the deployed implementation, not later README or benchmark-script commits. The `Milestone 5 CD` workflow creates an isolated `capstone-m5` CloudFormation stack in `us-east-1`, reusing `capstone-network` if present. It runs on `main` with manual inputs `allowed_client_cidr` (operator public IPv4/32), `key_name` (existing EC2 key pair name) and `instance_type` (`t3.medium` default, `t3.small` alternative). Temporary Academy AWS credentials are stored as GitHub Actions secrets. The observed deployment used Amazon Linux 2023, `t3.medium` and encrypted 24 GiB gp3 storage.

CloudFormation bootstraps the committed revision and signals completion after initial node/version/monitoring checks. The deployment verified all seven application nodes against the same full build SHA, 7/7 healthy targets and rejection of an unauthorised migration request. The API and SSH are restricted to the operator's CIDR; monitoring UIs bind to loopback and are reached through SSH. The demo API uses HTTP without general client authentication: synthetic data only. The workflow is create-only and does not automate in-place upgrades or data-preserving replacements.

Relevant workflows: [M3 CI](.github/workflows/ci.yml), [M4 observability CI](.github/workflows/m4-observability.yml), [M4 MCP CI](.github/workflows/m4-mcp.yml), [M5 actuator CI](.github/workflows/m5-actuators.yml), [M5 migration CI](.github/workflows/m5-rebalance.yml) and [M5 CD](.github/workflows/m5-deploy.yml). The last covers deployment; the migration CI exercises the round-trip and persistence on disposable Compose resources. Benchmark results come from actual experiments, not CI pass status.

See the [AWS deployment runbook](docs/runbooks/m5-aws-deployment.md) for exact provisioning, verification, access and cleanup instructions.

*Evidence to insert — successful Milestone 5 CD GitHub Actions run.*

![alt text](<deploy cd git hub.png>)

*Evidence to insert — CloudFormation CREATE_COMPLETE and EC2 instance details, with sensitive identifiers redacted as appropriate.*

<!-- ![AWS CloudFormation deployment](docs/screenshots/m5-cloudformation.png) -->

*Evidence to insert — deployment verification terminal showing seven nodes and matching build SHA.*

<!-- ![Verified AWS deployment](docs/screenshots/m5-deployment-verification.png) -->

## 7. Running and verifying the final system

### Local quick start

Prerequisites: Docker with Compose v2, Python 3.11-compatible environment, Git; Java and Maven for YCSB. Create a fresh virtual environment if needed:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt -r requirements-mcp.txt
python -m pytest -q
docker compose config --quiet
```

For a fresh local deployment, generate one migration token and preserve it privately for subsequent sessions (do not replace a token already in use). With a committed source revision, start the base services without the `scale` profile:

```bash
# Fresh local deployment only: keep the same token for all participating services.
export MIGRATION_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export BUILD_REVISION="$(git rev-parse HEAD)"
export WRITE_QUORUM=1 READ_QUORUM=3
docker compose up --build -d
curl -fsS http://localhost:8080/health
curl -fsS http://localhost:8080/ready
curl -fsS http://localhost:8080/version
curl -fsS http://localhost:8080/quorum
curl -fsS http://localhost:8080/shards/topology
```

Wait for initial registration/readiness before interpreting the checks. Existing persistent volumes may contain a different committed topology; inspect it before running demos. Do not use `down -v`. If continuing an existing deployment, use its original token and quorum configuration rather than generating new credentials.

Local UIs: [Prometheus](http://localhost:9090/targets), [Grafana](http://localhost:3000/d/capstone-m4), [Alertmanager](http://localhost:9093). Grafana's local disposable default is `admin` / `capstone-local-demo`; set a private password before first start for a non-demo installation. AWS generates its own password. Do not expose monitoring publicly.

To generate a small read workload:

```bash
TABLE="m5_demo_$(date +%s)"
python -m ops.workload --table "$TABLE" --seed
python -m ops.workload --table "$TABLE" --threads 4 --delay 0.1 --seconds 120
```

To observe a read-only scaling decision in another terminal (with the local Python environment active):

```bash
python -m ops.controller --confirm-capacity
```

Use apply only on the actual deployment host, after readiness and resource checks, with the original exported token. The demonstration policy is reproduced in the AWS instructions below.

### AWS access and operational demo

On the MacBook, use the actual public IP from the CloudFormation outputs and your own private key path. Keep the SSH tunnel running in a separate terminal:

```bash
ssh -N -i ~/path/to/key.pem -o ExitOnForwardFailure=yes \
  -L 19090:127.0.0.1:9090 -L 19093:127.0.0.1:9093 \
  -L 13000:127.0.0.1:3000 ec2-user@PUBLIC_IP
```

AWS monitoring: [Prometheus](http://localhost:19090/targets), [Grafana](http://localhost:13000), [Alertmanager](http://localhost:19093). Read the generated Grafana password privately from the host's root-only `.env`; never include it in the README or screenshots.

In an EC2 SSH session:

```bash
sudo -i
cd /opt/cloud-capstone
source .venv/bin/activate
set -a
. ./.env
set +a
free -h
df -h .
curl -fsS http://localhost:8080/shards/topology
# Fresh two-shard topology only:
bash scripts/verify_m5_deployment.sh "$BUILD_REVISION" 2
```

After inspecting capacity, topology, migration and health, start the controller on **EC2** (not on the MacBook). Create the log directory first:

```bash
mkdir -p data
python -m ops.controller --apply --confirm-capacity \
  --high 180 --low 150 --up-seconds 15 --down-seconds 30 \
  --cooldown 20 | tee data/m5-aws-autoscale-demo.jsonl
```

From a second EC2 session, activate `.venv`, seed a unique table and generate high then reduced traffic with `ops.workload` (16 threads, zero delay, 300 seconds; then one thread, 0.3-second delay, 240 seconds). Inspect decisions, committed generations, real shard-3 reads and active targets. Timing and threshold crossings are not guaranteed on a different dataset or host. Stop the controller with Ctrl-C only after any migration has finished; never run two controllers or a manual migration concurrently.

To reproduce the AWS adviser separately, stop local Compose services without deleting volumes, forward AWS 8080/9090/9093 to the corresponding free local ports, and keep Ollama running locally. Verify the forwarded `/version` first. With AWS workload generating samples and the controller stopped, run on the MacBook:

```bash
env -u MIGRATION_TOKEN python -m ops.adviser \
  --model qwen2.5:0.5b --capacity-available \
  --high 180 --low 150 --up-seconds 15 --observe-seconds 25 --debug-model
```

Do not run the applying controller on the MacBook through this tunnel. No Bedrock inference is required; its Academy access was not verified.

## 8. Performance evaluation

Full methodology, tables, migration statistics and limitations are in [M5 benchmark results](docs/m5-benchmark-results.md). Historical references: [M2 baseline](docs/m2-ycsb-baseline.md) and [M3 comparison](docs/m3-ycsb-comparison.md).

### Fixed-topology YCSB baseline

YCSB 0.17.0, Workloads A (50/50 reads/updates) and B (95/5), 1,000 records and 1,000 measured operations per workload, one thread, client on a MacBook and W=1/R=3 for M3/M5. Both M5 workloads completed with zero reported failures. Autoscaling was stopped for the fixed baseline.

| Metric | M2 | M3 W1/R3 | M5 W1/R3 |
| --- | ---: | ---: | ---: |
| A throughput (ops/s) | 3.99 | 8.74 | 9.26 |
| A READ p99 (ms) | 867.33 | 188.29 | 136.45 |
| B throughput (ops/s) | 3.26 | 8.76 | 9.21 |
| B READ p99 (ms) | 1047.55 | 168.06 | 141.95 |

![Historical YCSB comparison](docs/figures/m5-baseline-comparison.svg)

Relative to M2, M5 throughput was approximately 2.32× (A) and 2.83× (B). READ p99 was 84.3% and 86.4% lower. These are observed cross-milestone measurements, not an isolated autoscaling improvement: M2/M3 used t3.small, M5 used t3.medium, persistence/replication changed and client latency includes the network. The experiments were run on different dates. Single-run results and the small UPDATE sample in Workload B limit inference.

### YCSB gradual profile with autoscaling enabled

| Phase | Threads | Target ops/s | Actual throughput (ops/s) | READ p99 (ms) | UPDATE p99 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Low | 1 | 3 | 2.99 | 129.02 | 138.75 |
| Medium | 8 | 30 | 29.87 | 561.66 | 569.86 |
| High | 32 | Unlimited | 46.93 | 1064.96 | 969.73 |
| Recovery | 1 | 3 | 3.00 | 137.86 | 148.86 |

![YCSB gradual phase summary](docs/figures/m5-gradual-profile.svg)

All four processes exited with code 0, and the supplied return-code summaries contain 12,148 successful operations and no reported non-OK codes. Scale-up began during the profile, but the old two-shard generation 3 remained active at profile end. After replay and verification completed, generation 4 committed with three active shards. The final logical distribution was 745/762/633 (2,140 records); 633 changed-owner keys were verified, and 5,487 log events were replayed. The measured pre-commit write-fence interval was **69.23 seconds**. It is not a directly measured client outage, but demonstrates a material write-interruption risk. The benchmark ended before final cutover, so its successful operations do not establish uninterrupted writes during cutover or a high-load performance gain from the newly activated shard.

The final observed controller state had no eligible samples (p99 null, samples zero), so it did not scale down. The final observed AWS topology was generation 4 with three active shards. The separate read-load test above independently verified scale-in. Dedicated sudden-spike and sustained-high-load YCSB profiles were prepared but not executed. The complete gradual `telemetry.csv` was not available for the report, so YCSB time-series coverage is partial; no synthetic data was substituted.

*Evidence to insert — Grafana during YCSB gradual profile, if captured (absolute time range covering the run).*

<!-- ![YCSB gradual monitoring](docs/screenshots/m5-ycsb-gradual.png) -->

### Reproduction (optional, not required to view results)

From the allowed client, set `URL` to the actual AWS coordinator URL. For the baseline use a stable two-shard topology and stop other load/inference. The scripts create unique tables:

```bash
bash benchmark/run-ycsb.sh "$URL" smoke w1-r3
bash benchmark/run-ycsb.sh "$URL" baseline w1-r3
```

For a dynamic profile, keep the EC2 controller running and forward Prometheus to local port 19090. Set `TABLE` to an existing Workload A table with 1,000 loaded records:

```bash
python benchmark/run-m5-profile.py --url "$URL" --table "$TABLE" --profile gradual
# Prepared but not executed in the reported experiment:
# python benchmark/run-m5-profile.py --url "$URL" --table "$TABLE" --profile spike
# python benchmark/run-m5-profile.py --url "$URL" --table "$TABLE" --profile sustained
```

Run profiles sequentially and verify committed topology and health before starting another. Results are saved in `benchmark/results/` (normally ignored by Git). Preserve original output, configurations, controller logs and `telemetry.csv` outside the temporary Academy environment. The result directory names and evidence provenance are recorded in the benchmark report.

## 9. Final requirement coverage and limitations

| Requirement | Observed status |
| --- | --- |
| M4 metrics, structured logs and dashboard | Implemented; local and AWS monitoring verified |
| M4 alerts and follower recovery | Implemented; controlled failure/recovery and latency alert observed |
| M4 timestamp versioning and LWW | Implemented and locally tested |
| M4 MCP tool interface | Demonstrated locally with Claude Desktop |
| M5 health/readiness/build identity | Implemented; seven nodes verified in AWS |
| M5 latency autoscaling and real traffic on new shard | Complete 2 → 3 → 2 automatic read-load cycle observed in AWS |
| M5 background rebalancing and ownership distribution | Verified both directions in read-load demo; delayed scale-out in YCSB |
| M5 advisory Ops Agent | Local Ollama recommendation using AWS telemetry validated |
| M5 fixed YCSB comparison and gradual profile | Executed; delayed scale-up committed after profile |
| M5 dedicated YCSB spike and sustained profiles | Not executed; partial benchmark coverage |
| Optional human-approved agent execution and M4 incident automation | Not implemented |

Key architectural limitations and future work:

- One coordinator and one physical EC2 host are single failure domains. Logical sharding does not add CPU/RAM or protect against host/volume loss. No automatic leader election or multi-AZ consensus is implemented.
- W=1/R=3 trades read availability during a replica failure for strict quorum semantics. LWW is not linearizability or causality tracking.
- The final migration fence can interrupt writes; the 69.23-second interval under the larger workload is not suitable for a strict zero-write-downtime objective. Improve replay batching, bound verification under the fence and implement safe abort/retry before production use.
- Full ownership sampling and retained old copies add overhead; the sampling interval and retention strategy need further validation at scale.
- Demo authentication and application-level adviser separation are not a complete security boundary. Production would require TLS, real identities/authorisation, isolated execution and backup/restore validation.
- Autoscaler decisions depend on eligible observations; idle/missing telemetry is not sufficient for scale-in. Further workload tests and matched-instance repeated benchmarks are needed to calibrate policies and assess performance.

## 10. Design decisions and defence evidence

The OpenSpec proposals precede implementation: [M4 proposal](openspec/changes/m4-monitoring-and-handling-failures/proposal.md) and [M5 proposal](openspec/changes/m5-preparing-for-production/proposal.md). Preserve the original decision history in [ADRs](docs/adr/). The final README describes observed implementation and evidence rather than rewriting those proposals retrospectively.

| ADR | Decision |
| --- | --- |
| [012](docs/adr/ADR-012-observability-metrics.md) | Metrics and labels |
| [013](docs/adr/ADR-013-service-level-objectives.md) | SLIs, SLOs and alert thresholds |
| [014](docs/adr/ADR-014-mcp-agent-boundaries.md) | MCP authorisation and tool boundaries |
| [015](docs/adr/ADR-015-timestamp-lww.md) | Timestamp versioning and LWW |
| [016](docs/adr/ADR-016-latency-autoscaling.md) | p99-based scaling policy |
| [017](docs/adr/ADR-017-shard-rebalancing.md) | Rebalancing and durable cutover |
| [018](docs/adr/ADR-018-ops-agent-autonomy.md) | Read-only adviser and autonomy limits |

M4/M5 AI design review and the author's accept/refute responses are a separate defence deliverable. The review should address the single failure domain, write-fence cost and limits of LLM output validation. Do not treat a list of suggested topics as an actual AI critique transcript.

<!-- Add links to the completed M4/M5 AI design review transcript(s) here. -->

## 11. Evidence and cleanup

The italic evidence captions and commented image references above are placeholders, not claims that image files are committed. Add your own screenshots to `docs/screenshots/` using the suggested filenames (or paste/upload images directly in GitHub and replace the comments with the resulting Markdown). Keep the captions and remove each comment wrapper after adding its image. Redact keys, tokens, passwords, account identifiers and personal information before committing. Keep raw benchmark evidence alongside the report or in a separately retained submission archive; do not commit `.env`, PEM files or credentials.

Before closing the Academy session, retain the benchmark outputs and logs. Stop the applying controller only after migration commit/recovery, close tunnels when finished, and follow the deployment runbook for explicit resource cleanup. Deleting the application stack deletes its root volume and local data; do not delete a shared network while other stacks depend on it. No destructive cleanup is required merely to update this README.
