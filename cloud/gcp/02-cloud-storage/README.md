# Cloud Storage: a bucket baseline, a lifecycle that cuts the bill, generations for safe writes and V4 signed URLs

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-gcp-02-cloud-storage.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13, google-cloud-storage 3.18.2, cryptography 51.0.1, fake-gcs-server `fsouza/fake-gcs-server:1.56.1` in Docker, pytest 9.2.0. No Google Cloud project and no key file: signed URLs are made with a throwaway RSA key generated at run time. `make test` from inside this folder (38 unit and regression tests, 6 integration tests, a few seconds).

Builds on [01-iam-and-service-accounts](../01-iam-and-service-accounts/) (who may write and read the export bucket). Equivalents: [aws/02-s3](../../aws/02-s3/), [azure/02-blob-storage](../../azure/02-blob-storage/). Related in engineering-tutorials: [system-design/file-storage](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/file-storage).

![The export job writes with if_generation_match=0 so it only creates; a re-run replaces only the generation it read; a finance partner downloads with a 15-minute GET-only V4 signed URL that Cloud Storage checks (canonical request, RSA-SHA256 signature, expiry). The bucket has uniform bucket-level access, public access prevention and versioning; the lifecycle moves exports from STANDARD to NEARLINE at 30 days, COLDLINE at 90, ARCHIVE at 365 and deletes them after 7 years](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  J[export job] -- "upload, if_generation_match=0" --> B[("orders-exports<br/>versioned, UBLA, PAP enforced")]
  R[re-run] -- "upload, if_generation_match=n<br/>412 if someone wrote since" --> B
  P[finance partner] -- "GET signed URL (15 min)" --> B
  B -- "age 30" --> N[NEARLINE] -- "age 90" --> C[COLDLINE] -- "age 365" --> A[ARCHIVE] -- "age 2555" --> D[deleted]
  B -. "overwrite / delete keeps a noncurrent generation (30 days)" .-> V[old generations]
```

## The problem

The export bucket started as `gsutil mb` with defaults and grew habits:

- **Everything in STANDARD forever.** After a year, 18,250 GB at $0.020: $365.00 a month, rising by $30 every month, for files nobody opens after the first week.
- **Fine-grained ACLs and "make public" links.** Object ACLs granted access that the IAM policy did not show; a public link for a partner stayed public.
- **Two export runs, one file.** A retried job overwrote a good export with a half-written one; without versioning, nothing could bring the good one back once the default 7 days of soft delete were over.
- **Long-lived share links.** A partner received a link valid for 7 days, forwarded in a ticket.

## When to use it and when not to

**Use it when**

- Files are written once and read by name: exports, uploads, backups, build artefacts, data lake files.
- You want per-object storage classes and lifecycle rules, strong read-after-write consistency, and sharing through short-lived signed URLs.

**Do not use it when**

- You need a file system (POSIX locks, rename of directories, many small random writes): Filestore, or Parallelstore for HPC.
- You update records in place or query by fields: Firestore ([05-firestore](../05-firestore/)) or a database, with the large payloads stored here by reference.
- Objects change many times per second: each object accepts about one write per second.

## Requirements

**Functional**

- The export job creates `exports/<day>.csv` only if it does not exist; a re-run replaces only what it read.
- An overwritten or deleted export can be restored for 30 days, unless three newer versions replaced it first.
- A partner downloads one export with a link that expires in 15 minutes and works for GET only.

**Non-functional (`config/bucket.json`, `gcs_lesson/checks.py`)**

- Uniform bucket-level access, public access prevention enforced, versioning and 7-day soft delete, CMEK by default.
- Lifecycle to colder classes by age, each rule naming the class it moves from; deletes no earlier than the minimum storage duration of the class the object has reached, counted from its creation (a lifecycle move does not start the count again); noncurrent versions cleaned up; incomplete multipart uploads aborted.

## How it works

**Lifecycle and the bill** (`gcs_lesson/costs.py`, illustrative regional prices, 50 GB and 200 files a day):

| Configuration | Day 365 | Day 730 |
|---|---|---|
| no lifecycle | $365.00 | $730.00 |
| NEARLINE at 30 days only | $197.56 | |
| lesson lifecycle (NEARLINE 30, COLDLINE 90, ARCHIVE 365, delete 2555) | $115.18 | $137.38 |

**Generations** (`gcs_lesson/store.py`). Every write gets a new generation number, and a precondition turns an upload into compare-and-swap:

```python
blob.upload_from_string(data, if_generation_match=0)           # create only, 412 if it exists
blob.upload_from_string(data, if_generation_match=generation)  # replace only what was read
bucket.copy_blob(bucket.blob(name), bucket, name, source_generation=good)  # restore an old version
```

**V4 signed URLs** (`gcs_lesson/signed.py`). A canonical request (method, path, sorted query with algorithm, credential scope, date, expiry and signed headers, the headers themselves, `UNSIGNED-PAYLOAD`) is hashed into a string-to-sign and signed with the service account's RSA key. Signing is offline: no API call. The lesson builds it step by step, and a unit test shows the result is byte for byte what `google-cloud-storage` produces; `verify_v4` repeats the server's checks (signature, signed headers present, not expired, not from the future). In production the key never leaves Google: sign through the IAM Credentials `signBlob` API with an attached service account.

## Run it

```bash
make check   # the bucket definition: no problems
make bill    # with and without the lifecycle
make sign    # a signed URL with a throwaway key, step by step
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_gcp_storage_config.py` | unit | the bucket is clean; each of 10 rules fires on its own breakage; class by age; noncurrent rules leave live exports alone; the lifecycle cuts the bill by more than two thirds |
| `tests/unit/test_gcp_storage_signed_urls.py` | unit | GET and PUT URLs identical to the SDK's; canonical request shape; verification inside the window; a changed path or expiry, a missing signature, expiry, a future date, another method, a missing or different signed header and another key all fail |
| `tests/regression/test_gcp_storage_reports.py` | regression | the bill table; a signed URL's parts, canonical request and string-to-sign |
| `tests/integration/test_gcp_storage_fake_gcs.py` | integration | in fake-gcs-server: create-only refuses a second writer; replace-if-unchanged stops a stale one; 6 racing creators, one winner; overwrite and delete keep noncurrent generations and the good one is restored; a signed URL downloads the object |

**What fake-gcs-server does not do.** It does not check signatures (the lesson's verifier does), apply lifecycle rules, enforce IAM, uniform access or public access prevention (they are not even stored), or soft delete. It also reads `versions=True` as false, so `versions()` passes the string `"true"`, which Cloud Storage accepts too.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Storage bill grows every month | the bill table | lifecycle to colder classes by age, delete at end of retention |
| Access invisible in IAM | GS001 | uniform bucket-level access |
| Data made public | GS002 | public access prevention enforced (and an org policy) |
| Good export overwritten | `test_replace_if_unchanged_stops_the_stale_writer` | generation preconditions |
| Bad export cannot be undone | `test_overwrite_and_delete_keep_noncurrent_versions` | versioning + noncurrent cleanup rule |
| Old versions billed forever | GS009 | `daysSinceNoncurrentTime` / `numNewerVersions` delete rules |
| Shared link outlives its purpose | expiry tests | 15-minute V4 URLs, one object, one method |
| Early deletion charge | GS008 | delete no earlier than the reached class's minimum duration, counted from creation |

## Real-world notes

- **Autoclass** moves objects between classes by access instead of age; it suits buckets with unpredictable reads, at a management fee per object.
- **Signed URLs vs signed policy documents.** A POST policy document constrains browser uploads (size, content type, key prefix); a signed PUT URL is for one known object.
- **Object retention and bucket lock.** For records that must not be deleted (financial exports), a locked retention policy is stronger than a deny rule; it cannot be shortened once locked.
- **Request rate.** Ramp up gradually beyond about 1,000 writes per second per bucket, and avoid sequential names (dates first) for very high rates, so the load spreads across index ranges.
