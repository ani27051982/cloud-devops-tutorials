# Google Cloud: six lessons on the services the orders platform runs on, tested against local emulators

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13 with google-auth 2.63.7, google-cloud-storage 3.18.2, google-cloud-pubsub 2.44.1, google-cloud-firestore 2.34.3, functions-framework 3.10.3 and cryptography 51.0.1 (`requirements.txt`). Emulators as pinned Docker images: `gcr.io/google.com/cloudsdktool/google-cloud-cli:596.0.1-emulators` (Pub/Sub and Firestore) and `fsouza/fake-gcs-server:1.56.1` (Cloud Storage). No Google Cloud project, no key file, no credentials: clients use anonymous credentials against the emulators, and signed URLs use a throwaway RSA key generated at run time. CI: [.github/workflows/gcp.yml](../../.github/workflows/gcp.yml).

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -r cloud/gcp/requirements.txt
python -m pytest -m "unit or regression" cloud/gcp     # offline, seconds
python -m pytest -m integration cloud/gcp              # starts the emulators, fake-gcs-server and orders:dev in Docker
```

| Lesson | What it proves | Integration against |
|---|---|---|
| [01-iam-and-service-accounts](01-iam-and-service-accounts/) | A model of IAM's evaluation (deny policies first, then allow bindings, CEL conditions that fail closed) decides 16 scenarios, of which the first draft got 9 wrong; a checker finds 17 problems in the draft's bindings, service accounts and workload identity provider; GitHub deploys with no key | the real google-auth identity pool flow against a local token exchange and impersonation endpoint over TLS |
| [02-cloud-storage](02-cloud-storage/) | A bucket baseline (uniform access, public access prevention, versioning, soft delete, retention); a lifecycle that cuts a modelled bill from $365.00 to $115.18 a month after a year; generation preconditions for create-only and compare-and-swap writes; V4 signed URLs byte-identical to the SDK's | fake-gcs-server |
| [03-cloud-functions](03-cloud-functions/) | An HTTP function that publishes an event and an event function that consumes it, both idempotent; Invalid vs Transient errors decide retry; deploy files checked against 9 rules and turned into `gcloud` commands | functions-framework processes and the Pub/Sub emulator |
| [04-pubsub](04-pubsub/) | Ordering keys, filters, ack deadlines from handler latency, exponential retry, dead-letter topics with their IAM; a worker that extends leases, acks duplicates and drains; the first subscription hits 8 checks | the Pub/Sub emulator |
| [05-firestore](05-firestore/) | Order and outbox in one transaction, a counter that cannot drift, status transitions that cannot be lost, cursor paging, collection-group queries; the composite indexes the queries need, derived and checked (the first index file has 10 findings) | the Firestore emulator |
| [06-cloud-run](06-cloud-run/) | A service YAML whose PORT contract, startup and liveness probes, secrets, CPU and memory, scale and 10 s shutdown fit the orders service (the first draft fails 14 checks); the same container run with Cloud Run's PORT and SIGTERM rules | orders:dev in Docker |

## How the emulators are wired

- `cloud/_lib/cloudkit.py` pins both images and starts each emulator with `testkit.docker_run` on a free port; when `PUBSUB_EMULATOR_HOST`, `FIRESTORE_EMULATOR_HOST` or `STORAGE_EMULATOR_HOST` is already set it uses that instead.
- fake-gcs-server runs with the in-memory backend (the one that supports object versioning) and `-public-host`, so path-style URLs such as signed URLs resolve.
- Each test creates uniquely named buckets, topics, subscriptions and collections, so lessons share one emulator per session; the project id is `cdt-lessons`.

## What the emulators do not do

- **fake-gcs-server**: ignores lifecycle rules, IAM, uniform bucket-level access and public access prevention (lesson 02 checks those as documents and models the bill); reads the `versions` query parameter only as the string `true`; does not accept XML API uploads.
- **Pub/Sub emulator**: no IAM, so the dead-letter permissions are checked statically; ordering holds on first delivery but not for redeliveries; no exactly-once delivery; ack deadlines below 10 s are refused as in the service.
- **Firestore emulator**: no composite index enforcement (a query that fails with `FAILED_PRECONDITION` in production passes), and no quotas, billing or multi-region behaviour. Lesson 05 derives and checks the indexes instead.
- **Identity**: no metadata server or security token service; lesson 01 serves its own over TLS with a self-signed certificate, and the other lessons use anonymous credentials.
- **Cloud Functions and Cloud Run** have no emulator; functions-framework runs the functions with the same signature, and Docker runs the container with Cloud Run's PORT and shutdown rules.

## Equivalents in the other clouds

See the comparison table in [cloud/README.md](../README.md), and the sibling sections [aws](../aws/) and [azure](../azure/).
