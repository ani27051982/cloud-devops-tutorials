# ECS on Fargate: a task definition and service for orders that deploy, probe and stop cleanly

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-aws-06-ecs-fargate.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13, boto3 1.45.3, Moto 5.2.7 and Docker, Go 1.27 for the health-check binary, pytest 9.2.0. No AWS account. `make test` from inside this folder (45 unit and regression tests, 5 integration tests; the Docker ones need `orders:dev`, built by `make image`).

Builds on [01-iam-least-privilege](../01-iam-least-privilege/) (task role and execution role, trust policy for `ecs-tasks.amazonaws.com`) and the orders service in [apps/orders](../../../apps/orders/). Equivalents: [azure/06-container-apps](../../azure/06-container-apps/), [gcp/06-cloud-run](../../gcp/06-cloud-run/). Related in engineering-tutorials: [system-design/scalability/stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) and [system-design/scalability/auto-scaling](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/auto-scaling).

![An ALB target group with /healthz/ready and 15 s deregistration sends traffic to three Fargate tasks in private subnets; each task runs the orders container as user 65532 with a read-only root, a static /healthcheck binary as the container health check, DATABASE_URL from Secrets Manager via the execution role, and stopTimeout 40 s covering a 10 s drain and 15 s grace](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
sequenceDiagram
  participant E as ECS
  participant T as Task (orders)
  participant L as ALB target group
  E->>T: start (secrets pulled with the execution role)
  loop every 10 s, start period 20 s
    E->>T: /healthcheck -> GET /healthz/ready
  end
  L->>T: GET /healthz/ready (2 x 200) -> in service, slow start 30 s
  Note over E,T: deployment: 200% max, 100% min, circuit breaker with rollback
  E->>L: deregister old task (15 s)
  E->>T: SIGTERM
  T->>T: readiness 503, drain 10 s, finish requests within 15 s
  T-->>E: exit 0 (before stopTimeout 40 s, else SIGKILL)
```

## The problem

The first task definition the team wrote (`tests/regression/golden/first-draft-report.json`) fails 9 checks, and each of them is an incident seen in production:

- `cpu 256 / memory 4096` is not a Fargate size: `RegisterTaskDefinition` refuses it (`Invalid 'cpu' setting for task`; Terraform shows `No Fargate configuration exists for given values`), and the deploy stops there, at its last step.
- One role for execution and task: the application can read every secret the agent can.
- `image: orders:latest`: two tasks of the same revision can run different code, and rollback deploys whatever `latest` is now.
- `CMD-SHELL curl -f ...` health check on a distroless image: no shell, no curl, so the check always fails and ECS kills every task after its retries, in a loop.
- `DATABASE_URL` as a plain environment variable: visible to anyone with `ecs:DescribeTaskDefinition`.
- No `runtimePlatform`: an ARM64 image scheduled on X86_64 fails with `exec format error` at start.
- Root user and a writable root filesystem: one path traversal bug writes into the image's binaries.
- No log `mode`: it is left to the account. In `blocking` mode, the default until June 25, 2025 and still the one of an account that sets `defaultLogDriverMode` to it, a CloudWatch slowdown blocks `stdout` and the application stops answering. ECS now defaults to `non-blocking` with a 10 MB buffer.

## When to use it and when not to

**Use it when**

- You run long-lived HTTP services or workers in containers and do not want to patch or scale EC2 hosts.
- You need VPC networking per task (`awsvpc`), IAM per task, and integration with ALB, Secrets Manager and CloudWatch.
- Load is steady enough that per-second billing for always-on tasks is cheaper than per-request pricing.

**Do not use it when**

- Requests are rare and spiky: Lambda ([03](../03-lambda-and-api-gateway/)) costs less at low utilisation.
- You need GPUs, privileged containers, host networking or daemon sets: ECS on EC2 or EKS.
- The team already runs Kubernetes for everything else; a second orchestrator is a second set of skills.

## Requirements

**Functional**

- The container listens on `PORT` (8080), which equals the port mapping and the target group's port.
- The container health check and the target group both probe `/healthz/ready` (the orders contract).
- On `SIGTERM` the service drains and exits 0 within `stopTimeout`.

**Non-functional (`ecs_lesson/checks.py`)**

- Fargate size from the allowed table (512 CPU units / 1024 MiB, ARM64), container sums within the task.
- Distinct execution and task roles; the execution policy reads only `orders/*` secrets and writes only its own log group (linted with lesson 01's linter).
- Image tag pinned; non-root user (65532), read-only root filesystem, `ALL` capabilities dropped, init process enabled.
- Secrets via `valueFrom`; awslogs in `non-blocking` mode with a 25 MB buffer.
- `stopTimeout` (40 s) >= drain (10 s) + grace (15 s) + margin; deregistration delay (15 s) between 5 and 60 s, long enough for the slowest request.
- Service: 3 tasks across 3 private subnets, no public IP, min 100% / max 200%, circuit breaker with rollback, health check grace period.

## How it works

**The probe** (`healthcheck/main.go`, `Dockerfile`). The orders image is distroless, so the health check is a 30-line static Go binary that GETs `http://127.0.0.1:$PORT/healthz/ready` with a 2 s timeout. The Dockerfile copies it into `orders:dev` and declares the **same** health check as the task definition:

```dockerfile
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 CMD ["/healthcheck"]
```

```json
"healthCheck": {"command": ["CMD", "/healthcheck"], "interval": 10, "timeout": 3, "retries": 3, "startPeriod": 20}
```

ECS ignores the Dockerfile's `HEALTHCHECK`; `dockerfile_healthcheck()` parses it and a unit test asserts both are equal, so `docker run` locally behaves like the task on Fargate.

**Stop sequence.** ECS deregisters the task from the target group (15 s, `deregistration_delay`), sends `SIGTERM`, waits `stopTimeout` (40 s), then `SIGKILL`. The orders service turns readiness to 503 on `SIGTERM`, waits `DRAIN_DELAY_SECONDS` (10) so the load balancer stops sending, then gives requests `SHUTDOWN_GRACE_SECONDS` (15). `initProcessEnabled` puts an init process at PID 1 that forwards the signal and reaps children.

**The checks** (`ecs_lesson/checks.py`). `check_task_definition` and `check_service` return a list of problems as sentences; `make check` prints them for the lesson's files (none) and the regression test prints them for the first draft (9).

## Run it

```bash
make image      # orders:dev from apps/orders/go, then orders-ecs:dev with /healthcheck
make run        # the task's settings with docker run, on :8080
make check      # the static checks on taskdef/*.json
make test
```

With an AWS account, `aws ecs register-task-definition --cli-input-json file://taskdef/orders.json` and `aws ecs create-service --cli-input-json file://taskdef/service.json` after replacing the account id, subnets and security group.

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_aws_ecs_taskdef.py` | unit | the lesson's files have no problems; Dockerfile and task health checks are identical; the execution role policy passes lesson 01's linter; port and probe follow the orders contract; each rule on its own (15 cases, and 12 more in `test_aws_ecs_more_rules.py`); the Fargate sizes up to 32 vCPU; secrets in plain env; `PORT` vs port mapping; service rules (6 cases: deregistration, grace period, public IP, circuit breaker and more) |
| `tests/regression/test_aws_ecs_report.py` | regression | the 9 problems in the first draft |
| `tests/integration/test_aws_ecs_moto_and_docker.py` | integration | in Moto: register, create a service and run a task in created subnets; a new revision on every register. In Docker: the image's health check reports healthy; with a 60 s slow start the check reports unhealthy with status 503; `docker stop -t 40` exits 0 after draining |

**What is not tested here.** Fargate itself: Moto stores task definitions and services but runs nothing and does not evaluate health checks or deployments; the Docker tests cover the container's behaviour. The ALB is checked as a document.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Health check needs curl in a distroless image | first-draft rule; the Docker test runs the real probe | a static probe binary, or an ALB-only health check |
| Slow start killed before ready | `test_without_a_start_period_a_slow_start_is_unhealthy` | `startPeriod` longer than the worst start, `healthCheckGracePeriodSeconds` on the service |
| Requests cut off on deploy | `test_stop_timeout_covers_drain_and_grace` | `stopTimeout` > drain + grace; deregistration delay >= the slowest request |
| Bad revision rolls out everywhere | service rule: circuit breaker with rollback | `deploymentCircuitBreaker {enable, rollback}` |
| Invalid Fargate size | first-draft rule | sizes from the table; container sums within the task |
| App can read every secret | first-draft rule; execution policy lint | separate execution and task roles |
| CloudWatch slowdown stalls the app | first-draft rule | `mode: non-blocking`, `max-buffer-size` |

## Real-world notes

- **Image digests.** Teams pin tags in the task definition and let CI resolve them to digests at deploy time; ECS also records the digest it pulled since 2024, so tasks of one deployment run the same image even if a tag moves.
- **Capacity providers.** `FARGATE_SPOT` for workers that tolerate interruption (two-minute warning, `SIGTERM` as usual) cuts cost by up to 70%; keep a `FARGATE` base for services.
- **Scaling.** Target tracking on ALB requests per target or CPU, with scale-in cooldown longer than scale-out; the service's `minimumHealthyPercent` and scaling minimum together decide how many tasks survive an AZ outage.
- **ECS Exec** (`enableExecuteCommand`) is off here; turning it on needs SSM permissions in the task role and gives a shell into production, so teams gate it per environment.
- **Blue/green** with CodeDeploy (or ECS's native blue/green deployments) shifts traffic between two target groups with a test listener, at the cost of a second target group and a longer deploy.
