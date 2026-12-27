# Blob Storage: order exports with a hardened account, short SAS links, safe concurrent writers and lifecycle tiers

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-azure-02-blob-storage.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13, azure-storage-blob 12.31.1, Azurite 3.38.0 (`mcr.microsoft.com/azure-storage/azurite:3.38.0`) in Docker, pytest 9.2.0. No Azure subscription. `make test` from inside this folder (34 unit and regression tests, 10 integration tests).

Builds on [01-managed-identity](../01-managed-identity/) (who may read and write the container). Equivalents: [aws/02-s3](../../aws/02-s3/), [gcp/02-cloud-storage](../../gcp/02-cloud-storage/). Related in engineering-tutorials: [system-design/file-storage](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/file-storage).

![The export job writes exports/day.csv with an etag or a lease; a partner downloads one blob with a 15-minute read SAS that the service checks (resource b, permission r, https, start and expiry, signature); clients upload under uploads/ with a create SAS; the lifecycle moves exports from Hot to Cool, Cold and Archive by age](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  J[export job] -- "PUT, If-Match etag / lease" --> E["exports/ (private)"]
  P[partner] -- "GET ?sv&sr=b&sp=r&spr=https&se&sig" --> E
  U[client] -- "PUT ?sp=c" --> UP["uploads/ (7 days)"]
  E -- "> 30 days" --> C[Cool]
  C -- "> 90 days" --> D[Cold]
  D -- "> 180 days" --> A["Archive (offline)"]
  A -- "> 7 years" --> X[deleted]
```

## The problem

The orders platform writes a 50 GB export of the day's orders every night and shares some of them with partners. The first setup:

- **Container with `public_access=blob`** so partners could download with a plain link. Every export ever written was readable by anyone who guessed a date in the URL.
- **Account SAS valid for a year**, pasted into a partner's script: read, write and delete on every container. It could not be revoked without rotating the account key, which broke every other client.
- **Two export jobs** (a retry and the original) wrote the same file at the same time; the second, older run overwrote the newer one.
- **Everything in Hot**: after one year, 18,250 GB at $0.0230 is **$419.75 a month**, growing $25 every month, for files nobody reads after the first week.
- **Archive without thinking**: moving to Archive and back within 180 days pays the remaining days anyway (early deletion), and reading an archived blob fails with `409 BlobArchived` until a rehydration that takes up to 15 hours.

## When to use it and when not to

**Use it when**

- Files are written once and read whole: exports, backups, images, logs, data lake input.
- Readers outside your network need temporary access to single files (SAS), or the data must age into cheaper tiers automatically.
- You need immutability (version-level WORM), versioning or soft delete as protection against mistakes.

**Do not use it when**

- You need a file system with locks, renames and partial writes from many clients: Azure Files or a database.
- Data is small and updated in place many times a second: a database or a cache; every blob write is a whole-object write (or a block commit).
- You need hierarchical directories with atomic rename for analytics: enable the hierarchical namespace (Data Lake Storage Gen2) at account creation.

## Requirements

**Functional**

- Exports are written privately with `content_type`, `cache_control` and metadata (`day`, `rows`).
- A partner gets a link for one blob, read only, https only, 15 minutes by default, at most 60; optionally bound to an IP range.
- A client gets a create-only link for one name under `uploads/`: it uploads once and cannot overwrite.
- A writer that read an old version cannot overwrite a newer one (etag); one writer can hold the blob exclusively (lease); a finished export is never replaced by accident (`If-None-Match: *`).
- An overwritten export can be restored from a snapshot; an archived export cannot be read until rehydrated.

**Non-functional (`config/*.json`, `blob_lesson/checks.py`)**

- Account: TLS 1.2, https only, no anonymous access, shared keys off, no public network access, ZRS, versioning, blob soft delete 14 days, container soft delete 7 days.
- Lifecycle: exports to Cool after 30 days, Cold after 90, Archive after 180, deleted after 2,555 (7 years); old versions and snapshots deleted after 30 days; abandoned uploads after 7. Each tier is held at least as long as its early-deletion minimum (Cool 30, Cold 90, Archive 180 days).

## How it works

**SAS that limit the damage** (`blob_lesson/sas.py`):

```python
start, expiry = now - SKEW, now + dt.timedelta(minutes=minutes)   # 1..60 minutes, 5 min skew
return generate_blob_sas(account, container, blob, account_key=key,
                         permission=BlobSasPermissions(read=True),
                         start=start, expiry=expiry, ip=ip, protocol="https")
```

The token's fields are what the service checks: `sr=b` (one blob), `sp=r`, `spr=https`, `st`/`se`, and `sig`, an HMAC-SHA256 over all of them with the key. Change any field and the signature fails; that is why the IP range test sees a different `sig`. The regression golden holds the exact token for a fixed time and Azurite's public key:

```
st=2026-12-18T08%3A55%3A00Z&se=2026-12-18T09%3A15%3A00Z&sp=r&spr=https&sv=2026-10-06&sr=b&sig=TBdy...
```

The upload link has `sp=c` and nothing else. `w` looks harmless next to it, but it means "overwrite": with `sp=cw` whoever holds the link can replace the file until the link expires, also after you have checked it.

In Azure, with `allowSharedKeyAccess: false`, a SAS signed with the account key is refused. `generate_blob_sas` then takes a `user_delegation_key` instead of the `account_key`, obtained from `get_user_delegation_key` with the managed identity of lesson 01. `az storage account revoke-delegation-keys` ends every SAS signed that way, for the whole account; removing the identity's role assignment ends only its own.

**Writers** (`blob_lesson/store.py`). `update_if_unchanged` passes the etag it read with `MatchConditions.IfNotModified` (`If-Match`); a stale writer gets `412` and a `Conflict`. `leased()` acquires a 15 s lease: until released, writes without the lease id fail with `412 LeaseIdMissing`. `upload_blob` without `overwrite` sends `If-None-Match: *`, so a second "create" fails with `ResourceExistsError`.

**The policy's prefix names the container** (`config/lifecycle.json`). `prefixMatch` is compared with `<container>/<blob name>`, so the rule says `orders/exports/`. Written as `exports/`, it is a valid policy for a container called `exports`: Azure accepts it, it matches nothing here, and everything stays in Hot. The checker refuses a prefix that does not start with the container.

**Old versions count from the day they were written.** The rule deletes a version 30 days after its creation, and a version is created when its content is written, not when something overwrites it. If a job overwrites a 40-day-old export by mistake, the good version is already older than 30 days and the next lifecycle run deletes it; from then on only blob soft delete still holds it, for 14 days. That is the time you have to notice.

**Tiers and the bill** (`config/lifecycle.json`, `blob_lesson/tiers.py`). With 50 GB a day, after one year the lesson's policy holds 1,550 GB Hot, 3,000 Cool, 4,500 Cold and 9,200 Archive:

| Policy (after 365 days) | Storage | Transitions | Total per month |
|---|---|---|---|
| everything Hot | $419.75 | $0.00 | $419.75 |
| Cool after 30 days only | $244.40 | $0.06 | $244.46 |
| lesson policy | $104.44 | $0.23 | $104.67 |
| everything Hot, after 2 years | $839.50 | $0.00 | $839.50 |
| lesson policy, after 2 years | $126.34 | $0.23 | $126.57 |

The prices are illustrative ZRS list prices; the ratios are what matter, and Archive's read and rehydration charges are left out because 7-year-old exports are read rarely.

## Run it

```bash
make check        # account and lifecycle checks
make bill         # the bill with and without the policy
make azurite-up   # optional: Azurite on :10000; the tests otherwise start their own
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_azure_blob_config.py` | unit | the lesson's account and lifecycle are clean; 9 account rules, among them that public network access is the default and needs rules that deny; early deletion between Cold and Archive; tiers colder with age and ending in delete; a rule without a prefix, or with one that names no container; read SAS and upload SAS fields; lifetime bounds; the IP range is signed |
| `tests/unit/test_azure_blob_tiers.py` | unit | tier by age at every boundary; prices fall with colder tiers; no policy means all Hot |
| `tests/regression/test_azure_blob_bill.py` | regression | the bill for five policy and age pairs; the exact SAS token for a fixed time |
| `tests/integration/test_azure_blob_azurite.py` | integration | in Azurite: private container and metadata; a read SAS reads that blob only (no write, no other blob) and an https-only SAS is refused over http; an expired SAS is refused; an upload SAS uploads once, cannot overwrite and cannot read; etag stops a lost update; a lease makes one writer exclusive, and only a held lease counts as a conflict; a snapshot restores an overwritten export; Archive is offline until rehydrated; create-only uploads |

**What Azurite does not show.** Lifecycle management (a service-side job that runs once a day in Azure), versioning and soft delete (`Current API is not implemented yet` for undelete), user delegation keys, and real rehydration time (Azurite rehydrates at once). The lifecycle is tested as a document and as a cost model.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Anonymous container | `test_container_is_private_and_exports_carry_metadata`; `allowBlobPublicAccess` rule | private containers; SAS for sharing |
| Long-lived, broad SAS | lifetime bound and `sr=b`, `sp=r` tests | per-blob, per-operation, minutes; user delegation SAS so they can be revoked |
| SAS sent over http | Azurite refuses `spr=https` over http | `protocol="https"`; https-only account |
| Lost update from a retried job | `test_etag_stops_a_lost_update` | `If-Match` with the etag read |
| Two writers at once | `test_a_lease_makes_one_writer_exclusive` | lease, or one writer by design (a queue in lesson 04) |
| Bad export overwrote a good one | `test_snapshot_restores_an_overwritten_export` | versioning (Azure) or a snapshot before overwrite |
| Early deletion fees | `test_archive_too_soon_after_cold_costs_an_early_deletion_fee` | keep each tier at least its minimum days |
| Reading an archived export in an incident | `test_archive_tier_is_offline_until_rehydrated` | keep what you may need quickly in Cold; rehydrate with High priority (under an hour for blobs under 10 GB) at extra cost |

## Real-world notes

- **Shared keys off, Entra ID on.** Teams disable shared key access per account (Azure Policy can deny accounts that allow it); every SAS then becomes a user delegation SAS, limited to 7 days and tied to an identity.
- **Immutability.** For audit exports, a version-level immutability policy (time-based retention, optionally locked) makes blobs undeletable even by account owners; it is the cloud equivalent of WORM storage.
- **Large files** go up in blocks (`stage_block`, `commit_block_list`) in parallel; the SDK does this automatically above `max_single_put_size`. A failed upload leaves uncommitted blocks that expire after 7 days.
- **Private endpoints** keep the account off the internet; partners then get data through a download service or a separate account with public access only for SAS.
- **Last access time tracking** lets lifecycle rules use `daysAfterLastAccessTimeGreaterThan` and move back to Hot on access, at the cost of a small charge per tracked read.
