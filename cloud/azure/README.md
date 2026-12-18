# Azure: six lessons on the services the orders platform runs on, tested against local emulators

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13 with azure-identity 1.27.1, azure-storage-blob 12.31.1, azure-storage-queue 12.18.2, azure-servicebus 7.15.0, azure-cosmos 4.17.2 and azure-functions 2.4.0 (`requirements.txt`). Emulators as pinned Docker images: Azurite 3.38.0, the Cosmos DB Linux emulator `vnext-EN20261123`, the Azure Functions Python host `4.1056.250-2-python3.13`, and (opt-in) the Service Bus emulator 2.0.1 with SQL Server 2022 CU27. No Azure subscription, no credentials: clients use the emulators' published development keys. CI: [.github/workflows/azure.yml](../../.github/workflows/azure.yml).

```bash
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -r cloud/azure/requirements.txt
python -m pytest -m "unit or regression" cloud/azure     # offline, seconds
python -m pytest -m integration cloud/azure              # starts Azurite, Cosmos DB, a Functions host, orders:dev in Docker
```

| Lesson | What it proves | Integration against |
|---|---|---|
| [01-managed-identity](01-managed-identity/) | The credential chain picks managed identity in Azure and developer credentials elsewhere, with no secret in config; a role-assignment checker (built-in role GUIDs, scope levels, ABAC conditions) catches 7 problems in a first draft | a local stand-in for the platform's identity endpoint, and Azurite |
| [02-blob-storage](02-blob-storage/) | An account baseline (ZRS, TLS 1.2, no public access, no shared key, versioning, soft delete); lifecycle tiers that cut a modelled bill from $419.75 to $104.67 a month; short, read-only, https SAS; etag-conditional writes, leases and snapshot restore | Azurite (Blob) |
| [03-functions](03-functions/) | An HTTP function that queues an event (202 + Location), a queue trigger that writes a blob, a blob input binding, a timer; idempotent order ids; poison messages after `maxDequeueCount` | the real Functions host in Docker with Azurite |
| [04-service-bus](04-service-bus/) | Peek-lock, dead-lettering after max deliveries, duplicate detection, sessions in order, lock expiry, TTL to the DLQ: 8 scenarios run on an in-memory model always and on the emulator when opted in | the Service Bus emulator (opt-in, see below) |
| [05-cosmos-db](05-cosmos-db/) | A partition key chosen from a synthetic workload (`/customerId`; `/status` would hold 305 GB in one partition); an RU budget ($531.44 provisioned, $139.50 autoscale); order + outbox in one transactional batch; etag concurrency; patch increments; composite indexes | Cosmos DB emulator (vnext, NoSQL over http) |
| [06-container-apps](06-container-apps/) | A Container App YAML whose probes, ports, secrets, grace period and HTTP scale rule match the orders service's contract (the first draft fails 15 checks); the same probes replayed against the real container | orders:dev in Docker |

## How the emulators are wired

- `cloud/_lib/cloudkit.py` pins every image and starts each emulator with `testkit.docker_run` on a free port; when `AZURITE_BLOB_ENDPOINT` or `COSMOS_ENDPOINT` is set (CI's job services) it uses those instead.
- Lesson 03 builds its own image `FROM` the pinned Functions host and starts it on a private Docker network with its own Azurite (Blob and Queue), so the host's storage connection string points at a container name.
- Each test creates uniquely named containers, queues and databases, so lessons share one emulator per session.

## The Service Bus emulator is opt-in

The emulator stores its state in SQL Server, and both images require accepting Microsoft's licences (`ACCEPT_EULA=Y`). Nothing in this repository accepts them for you:

- Locally: `ACCEPT_EULA=Y make servicebus-up` in [04-service-bus](04-service-bus/), then export the connection string it prints.
- In CI: the `servicebus` job runs only when the repository variable `RUN_SERVICEBUS_EMULATOR` is `true`.
- Without either, lesson 04's 8 emulator scenarios are skipped; the same scenarios still run against its in-memory model, and the topology and emulator `Config.json` are still checked.

## What the emulators do not do

- **Azurite**: no soft-delete undelete, no account-level settings (TLS version, public access, replication: those are checked as documents), rehydration from Archive is immediate, and the 3.38 queue service needs `--skipApiVersionCheck` for azure-storage-queue 12.18.
- **Cosmos DB emulator (vnext)**: every request costs 1 RU, no throttling (429), no physical partitions, `max_item_count` paging not honoured, a single region. Lesson 05 models RUs and partitions instead.
- **Service Bus emulator**: no management API (entities come from `Config.json`), a fixed namespace, limits lower than the service's.
- **Identity**: no Entra ID token service; lesson 01 fakes the metadata endpoints, and the other lessons use connection strings with the emulators' development keys, which production replaces with managed identity.
- **Container Apps** has no emulator; lesson 06 checks the YAML and runs the container with Docker.

## Equivalents in the other clouds

See the comparison table in [cloud/README.md](../README.md), and the sibling sections [aws](../aws/) and [gcp](../gcp/).
