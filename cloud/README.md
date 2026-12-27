# Cloud: AWS, Azure and Google Cloud, six lessons each on the same orders platform

Author: Animesh Kumar Dubey

> Python 3.13 with each provider's SDK pinned in `cloud/<provider>/requirements.txt`; Docker for the emulators. No cloud account, no credentials and no secrets: every integration test runs against a local emulator pinned by tag (Moto for AWS; Azurite, the Cosmos DB emulator, the Functions host and an opt-in Service Bus emulator for Azure; the gcloud Pub/Sub and Firestore emulators and fake-gcs-server for Google Cloud). One workflow per provider: [aws.yml](../.github/workflows/aws.yml), [azure.yml](../.github/workflows/azure.yml), [gcp.yml](../.github/workflows/gcp.yml).

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -r cloud/aws/requirements.txt     # or azure, or gcp
python -m pytest -m "unit or regression" cloud/aws                  # offline, seconds
python -m pytest -m integration cloud/aws                           # starts the emulators in Docker
```

Each provider section has its own index: [aws](aws/), [azure](azure/), [gcp](gcp/). Every lesson follows the same shape: a first draft that worked on day one and failed review, a checker that names each problem, the fixed configuration, and tests that run the fixed version against an emulator. The services in each row are the ones the orders service in [apps/orders](../apps/orders/) uses on that cloud, so the three lessons in a row solve the same problem.

## The same problem on three clouds

| Problem | AWS | Azure | Google Cloud |
|---|---|---|---|
| Who may do what, with no long-lived keys | [01 IAM least privilege](aws/01-iam-least-privilege/): identity, resource and session policies, SCPs, permissions boundaries | [01 Managed identity](azure/01-managed-identity/): managed identities, RBAC role assignments, ABAC conditions | [01 IAM and service accounts](gcp/01-iam-and-service-accounts/): allow and deny policies, CEL conditions, workload identity federation |
| Object storage for exports | [02 S3](aws/02-s3/) | [02 Blob Storage](azure/02-blob-storage/) | [02 Cloud Storage](gcp/02-cloud-storage/) |
| An HTTP endpoint and an event handler without servers | [03 Lambda and API Gateway](aws/03-lambda-and-api-gateway/) | [03 Functions](azure/03-functions/) | [03 Cloud Functions](gcp/03-cloud-functions/) |
| Order events between services | [04 SQS and SNS](aws/04-sqs-and-sns/) | [04 Service Bus](azure/04-service-bus/) | [04 Pub/Sub](gcp/04-pubsub/) |
| The orders database (NoSQL) | [05 DynamoDB](aws/05-dynamodb/) | [05 Cosmos DB](azure/05-cosmos-db/) | [05 Firestore](gcp/05-firestore/) |
| The orders container in production | [06 ECS on Fargate](aws/06-ecs-fargate/) | [06 Container Apps](azure/06-container-apps/) | [06 Cloud Run](gcp/06-cloud-run/) |

## Where the equivalents differ

| Concern | AWS | Azure | Google Cloud |
|---|---|---|---|
| Credential for a workload | IAM role (instance profile, task role, execution role) | managed identity (system- or user-assigned) | attached service account |
| CI deploys with no stored key | GitHub OIDC to `sts:AssumeRoleWithWebIdentity` | federated identity credential on an app registration or managed identity | workload identity federation pool and provider |
| Explicit deny | IAM and SCP `Deny` statements | deny assignments (created by Azure for managed apps and deployment stacks, not written by hand) | IAM deny policies |
| Cheaper storage for old objects | S3 lifecycle to Standard-IA, Glacier tiers | Blob lifecycle to Cool, Cold, Archive | lifecycle to Nearline, Coldline, Archive |
| Short-lived link to one object | presigned URL (SigV4) | SAS (user delegation preferred) | V4 signed URL |
| Write only if unchanged | `If-Match` on the ETag, conditional `PutObject` | `If-Match` on the ETag, leases | `ifGenerationMatch` precondition |
| Queue and fan-out | SQS queues, SNS topics with filter policies | Service Bus queues, topics with subscription rules | Pub/Sub topics, subscriptions with filters |
| Message ordering | SQS FIFO message groups | sessions | ordering keys |
| Failed messages | redrive policy to a DLQ (`maxReceiveCount`) | dead-letter sub-queue (`MaxDeliveryCount`) | dead-letter topic (`maxDeliveryAttempts`, 5 to 100) |
| Processing time per message | visibility timeout | peek-lock duration and lock renewal | ack deadline and lease extension |
| Multi-item atomic write | `TransactWriteItems` (up to 100 items) | transactional batch in one partition key | transactions and batched writes |
| Optimistic concurrency | condition expression on a version attribute | `If-Match` on `_etag` | transaction reads, or `update_time` precondition |
| Container platform without a cluster | ECS on Fargate | Container Apps | Cloud Run |
| Time between SIGTERM and SIGKILL | `stopTimeout`, up to 120 s | `terminationGracePeriodSeconds` | fixed 10 s |
| Traffic only to ready containers | target group health check, container health check | startup, liveness and readiness probes | startup probe, then routing until SIGTERM (a readiness probe is optional) |
| Local emulator in these lessons | Moto | Azurite, Cosmos DB emulator, Functions host, Service Bus emulator | gcloud Pub/Sub and Firestore emulators, fake-gcs-server |

## What emulators cannot prove

Every section lists the gaps of its emulators in its index. In short: none of them enforces IAM the way the cloud does (Moto can, partially, when asked), none models billing, quotas or throttling, and none reproduces multi-region behaviour. The lessons cover those with documents checked statically (policies, bucket settings, service YAML) and with small models (an IAM evaluator, RU and storage bills, KEDA replica arithmetic) whose numbers are pinned in regression goldens. A deploy to a test account is still the only proof that the configuration is accepted.

## Related

- In this repository: [docker](../docker/) (the image the container lessons run, and [graceful shutdown](../docker/04-signals-and-graceful-shutdown/)), [kubernetes](../kubernetes/) (the same probes and scaling on a cluster), [terraform](../terraform/) (provisioning).
- In engineering-tutorials: [system-design/architectures/serverless](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/serverless), [system-design/architectures/event-driven](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/event-driven), [system-design/messaging/dead-letter-queues](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/messaging/dead-letter-queues), [system-design/databases/sql-vs-nosql](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/databases/sql-vs-nosql), [system-design/file-storage](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/file-storage) and [system-design/scalability/stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services).
