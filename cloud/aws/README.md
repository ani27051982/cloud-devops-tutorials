# AWS: six lessons on the services the orders platform runs on, tested against Moto

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13 with boto3 1.45.3 (`requirements.txt`), Moto 5.2.7 as a Docker image (`motoserver/moto:5.2.7`), Docker for lesson 06. No AWS account, no credentials: the clients use Moto's fake keys and an endpoint URL. CI: [.github/workflows/aws.yml](../../.github/workflows/aws.yml).

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -r cloud/aws/requirements.txt
python -m pytest -m "unit or regression" cloud/aws     # offline, seconds
python -m pytest -m integration cloud/aws              # starts Moto in Docker
```

| Lesson | What it proves | Integration against |
|---|---|---|
| [01-iam-least-privilege](01-iam-least-privilege/) | An IAM policy evaluator (explicit deny, SCP-style guardrails, permissions boundary, resource and session policies, condition operators) decides 19 scenarios as AWS documents them; a linter catches 7 classes of over-broad policy; Moto accepts the lesson's policies, rejects malformed ones and agrees with the evaluator on Allow/Deny | Moto IAM and STS, plus a Moto with IAM enforcement |
| [02-s3](02-s3/) | A bucket baseline (block public access, SSE-KMS with bucket keys, TLS-only and KMS-key-pinned policy, lifecycle tiers) checked as documents; versioning restores deleted and overwritten exports; presigned URLs expire and are scoped; the lifecycle cuts a modelled bill from $419.75 to $128.80 a month | Moto S3 |
| [03-lambda-and-api-gateway](03-lambda-and-api-gateway/) | One handler for HTTP API and REST payloads; nested timeouts and reserved concurrency in the SAM template; idempotent creates under 8 concurrent retries; atomic ids under 30 concurrent creates | a local HTTP adapter + Moto DynamoDB, Lambda, API Gateway v2 |
| [04-sqs-and-sns](04-sqs-and-sns/) | Fan-out with subscription filter policies; visibility = 6x processing; DLQs that outlive their source; a consumer that handles duplicates, crashes and two competing pollers exactly once | Moto SNS, SQS, DynamoDB |
| [05-dynamodb](05-dynamodb/) | A single-table design written from 6 access patterns; orders written in one transaction; optimistic locking where 10 racing writers make exactly one transition; signed pagination cursors; a sparse index | Moto DynamoDB |
| [06-ecs-fargate](06-ecs-fargate/) | A Fargate task definition and service that pass every static check (the first draft fails 9); a distroless health-check binary identical in Dockerfile and task; a stop sequence that drains within `stopTimeout` | Moto ECS + the image in Docker |

## How the emulator is wired

- `cloud/_lib/cloudkit.py` pins the Moto image and starts it with `testkit.docker_run` on a free port; when `MOTO_ENDPOINT` is set (CI's job service) it uses that one instead.
- `cloudkit.aws_client(service, endpoint)` builds every client with region `eu-west-1`, Moto's fake keys, SigV4 for S3 and standard retries, so lesson code takes a client and never reads credentials itself.
- Each test creates its own uniquely named resources, so all lessons share one Moto per session.

## What Moto does not do

Moto is a faithful API emulator for the calls these lessons make, but not a simulator of AWS's behaviour. The lessons test those parts as documents and say so in each README:

- IAM: with `INITIAL_NO_AUTH_ACTION_COUNT` Moto enforces Allow and Deny on actions and resources but **ignores `Condition` blocks**, and it applies bucket-policy denies unconditionally. Lesson 01's own evaluator covers conditions; lesson 02 tests data operations without the bucket policy attached.
- Lambda `Invoke` needs Docker inside the Moto container; lesson 03 calls the handler in process.
- ECS stores tasks but starts no containers; lesson 06 runs the image with Docker.
- No throttling, no hot partitions, no GSI lag, no costs.
