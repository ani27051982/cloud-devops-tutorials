# S3 for exports: private by default, versioned, encrypted with KMS, tiered by age, shared by presigned URL

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-aws-02-s3.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13, boto3 1.45.3, Moto 5.2.7 in Docker, pytest 9.2.0. No AWS account. `make test` from inside this folder (25 unit and regression tests, 7 integration tests, about 10 s).

Builds on [01-iam-least-privilege](../01-iam-least-privilege/): the bucket policy here is evaluated with that lesson's evaluator, and the task role there may only upload with SSE-KMS. Equivalents: [azure/02-blob-storage](../../azure/02-blob-storage/), [gcp/02-cloud-storage](../../gcp/02-cloud-storage/). Related in engineering-tutorials: [system-design/file-storage](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/file-storage) (how an object store is built inside).

![The exports bucket: the orders task, a browser and an analyst go through Block Public Access and a bucket policy that denies plain http, old TLS, other KMS keys and old signatures; objects live in STANDARD for 30 days, STANDARD_IA until day 90 and GLACIER_IR until day 365; versioning turns deletes into markers and noncurrent versions expire after 60 days](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  W[orders task<br/>PutObject + SSE-KMS] --> P{bucket policy}
  B[browser<br/>presigned PUT, uploads/ only] --> P
  A[analyst<br/>presigned GET, 5 min] --> P
  P -->|TLS 1.2+, our key,<br/>signature < 10 min| S[(exports bucket<br/>versioned)]
  S -->|day 30| IA[STANDARD_IA]
  IA -->|day 90| G[GLACIER_IR]
  G -->|day 365| E[expired]
  S -.->|delete| M[delete marker<br/>undelete = remove marker]
```

## The problem

The orders service writes a CSV export every few minutes: about **50 GB and 2,000 objects a day**. Three things go wrong with a bucket created with defaults and forgotten:

1. **Cost grows without bound.** Everything stays in STANDARD forever: after one year that is 18,250 GB and **$419.75 a month**, after two years $839.50, and it keeps climbing. Almost nobody reads an export older than a month.
2. **Data is one call away from gone.** Without versioning, a buggy job that overwrites `exports/2026-12-18.csv`, or a `DeleteObject` with the wrong prefix, loses the data. With versioning but no rule for old versions, the bill doubles silently instead.
3. **Sharing leaks.** Teams make a prefix public "for a day" or hand out week-long presigned URLs. Every big S3 data leak in the news was a bucket that was readable by someone it should not have been.

This lesson builds the bucket so none of the three can happen, and puts a number on the lifecycle: **$128.80 a month** at day 365 instead of $419.75, and flat at $140.80 from day 425 on.

## When to use it and when not to

**Use it when**

- Objects are written once and read rarely after a few weeks: exports, reports, logs, backups, uploads.
- You must be able to undo deletes and overwrites for a while (versioning plus a noncurrent expiry).
- Clients need temporary access to single objects without AWS credentials: presigned URLs.

**Do not use it (or not like this) when**

- Objects are small (below 128 KB): STANDARD_IA and GLACIER_IR bill every object as at least 128 KB, and each transition costs a request. Batch them first, or keep them in STANDARD.
- Access is unpredictable: S3 Intelligent-Tiering moves objects by observed access for a small monitoring fee per object, without retrieval charges.
- You need an immutable audit trail: versioning can be suspended and versions deleted by anyone with the permission. Use S3 Object Lock (compliance mode) on a bucket created with it.
- Many readers need the same objects at low latency: put CloudFront in front instead of presigning every request.

## Requirements

**Functional**

- Block Public Access with all four switches on; object ownership `BucketOwnerEnforced` (ACLs disabled).
- Versioning enabled; delete creates a marker; undelete and roll back without losing history.
- Default encryption SSE-KMS with a customer key and a bucket key; uploads carry the key explicitly.
- Bucket policy: deny plain HTTP, deny TLS below 1.2, deny uploads naming another KMS key, deny downloads whose signature is older than 10 minutes.
- Lifecycle: `exports/` to STANDARD_IA at 30 days, GLACIER_IR at 90, expire at 365; noncurrent versions to IA at 30 days, deleted at 60 days; abort incomplete multipart uploads after 7 days; `tmp/` expires after 1 day and is deleted a day later; expired delete markers removed.
- Presigned GET for 1 s to 1 h; presigned PUT only under `uploads/` and bound to one content type.

**Non-functional**

- The configuration lives in `config/*.json` in the API's own shape, so the same files work with boto3, the CLI (`--cli-input-json`) and Terraform's `jsonencode`.
- Review rules run offline (`s3_lesson/checks.py`); the cost model is deterministic and stored as a golden file.

## How it works

**Order of the baseline** (`s3_lesson/bucket.py`, `apply_baseline`). Create the bucket with `ObjectOwnership=BucketOwnerEnforced`, then Block Public Access, then versioning, encryption, lifecycle and policy. Public access is blocked before the first object can exist.

**Encryption** (`config/encryption.json`):

```json
{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": "alias/orders-exports"},
 "BucketKeyEnabled": true}
```

SSE-KMS puts every decrypt in CloudTrail and under the key policy, which SSE-S3 does not. Without `BucketKeyEnabled`, every object operation calls KMS: 2,000 uploads a day plus reads, billed per 10,000 requests and subject to KMS request quotas. The bucket key cuts those calls by orders of magnitude.

**The policy's one subtle statement** (`config/bucket-policy.json`):

```json
"Condition": {"StringNotEquals": {"s3:x-amz-server-side-encryption-aws-kms-key-id": "${kms_key_arn}"},
              "Null": {"s3:x-amz-server-side-encryption-aws-kms-key-id": "false"}}
```

A negated operator is **true when the key is missing**, so `StringNotEquals` alone would deny every upload that relies on the bucket default. `StringNotEqualsIfExists` has the same effect. The `Null: false` line limits the deny to requests that name a key, and name the wrong one. `test_bucket_policy_denies_http_old_tls_wrong_key_and_old_signatures` checks all of it with lesson 01's evaluator.

**Lifecycle rules and their minimums** (`s3_lesson/checks.py`). S3 bills STANDARD_IA for at least 30 days and GLACIER_IR for at least 90. So leaving IA after 15 days, or expiring GLACIER_IR objects at day 120, pays for storage you no longer have. The checker computes this from the waterfall table in `CLASSES` and also flags a versioned bucket without `NoncurrentVersionExpiration` and a bucket without `AbortIncompleteMultipartUpload` (parts of failed multipart uploads are invisible in listings and billed forever). The 30 days before the first transition are this lesson's choice: until July 2026 S3 refused a move to STANDARD_IA or ONEZONE_IA before day 30, now it accepts day 0. Exports are read mostly in their first month, and an IA class charges for every GB read.

**Expiring is not deleting on a versioned bucket.** `Expiration` at day 365 only adds a delete marker; the export itself becomes a noncurrent version and is billed until `NoncurrentVersionExpiration` removes it 60 days later. `NewerNoncurrentVersions: 3` looks like a cheap safety net next to that, but S3 deletes a noncurrent version only when three newer noncurrent ones exist. An export is written once, so its only version is always among the newest three and would stay, and cost, forever. The checker refuses that combination; use it on keys that are overwritten and never expire.

**What the lifecycle is worth** (`s3_lesson/cost.py`, `make bill`). 50 GB a day in 2,000 objects, eu-west-1 list prices as used in the lesson (STANDARD $0.023, STANDARD_IA $0.0125, GLACIER_IR $0.004 per GB-month; transitions $0.01 and $0.02 per 1,000):

| Setup | GB by class at day 365 | Monthly bill | At day 730 |
|---|---|---|---|
| no lifecycle | STANDARD 18,250 | $419.75 | $839.50 |
| STANDARD_IA at 30 days only | STANDARD 1,500, IA 16,750 | $244.48 | grows |
| this lesson's rule | STANDARD 1,500, IA 3,000, GLACIER_IR 13,750 | **$128.80** | $140.80 |

The $12.00 more at day 730 are the 60 days of expired exports (3,000 GB in GLACIER_IR) that wait for their deletion. Retrieval fees, the 128 KB minimum and KMS requests are left out on purpose; check the pricing page before you rely on the numbers.

**Versions** (`versions`, `undelete`, `roll_back`). A delete on a versioned bucket only adds a delete marker; `GetObject` then returns `NoSuchKey`. `undelete` deletes the marker (by its version id), and the previous version is current again. `roll_back` copies an old version on top, so a bad overwrite is undone without deleting anything.

**Presigned URLs.** SigV4 (`signature_version="s3v4"`), `X-Amz-Expires` checked by the helper (at most 1 hour here; SigV4 allows 7 days, which is a week-long credential in a chat log). A PUT URL signs the `Content-Type` header, so the uploader cannot store HTML where you expected a PNG. The bucket policy's `s3:signatureAge` condition caps the age of a download's signature at 10 minutes, whatever the URL says: a GET URL made for an hour stops after ten minutes. Uploads are not under that statement.

## Run it

```bash
make setup PYTHON=/path/to/venv/bin/python
make bill          # the bill at day 365 without and with the lifecycle, as JSON
make test          # Moto starts in Docker for the integration tests
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_aws_s3_config.py` | unit | the configuration passes every review rule; five broken lifecycles, a missing multipart abort, SSE-S3 and KMS without a bucket key are each caught; an early move to STANDARD_IA is accepted; an expired export is billed until its noncurrent version is deleted; the bucket policy denies http, TLS 1.1, an old signature and a wrong key, and allows an upload that relies on the default key; presigned URLs are SigV4, short and bound to prefix and content type |
| `tests/unit/test_aws_s3_bucket_inprocess.py` | unit | the baseline, uploads, undelete, roll back and presigning on Moto inside the test process; the history of a key is complete beyond one page |
| `tests/regression/test_aws_s3_cost.py` | regression | the monthly bill for five setups and the rendered bucket policy |
| `tests/integration/test_aws_s3_moto.py` | integration | the baseline reads back from S3 exactly; uploads are SSE-KMS with our key; delete, undelete and roll back keep every version; a presigned PUT and GET work over plain HTTP clients; a missing key is 404 |

**What Moto does not show.** Moto applies a bucket policy's `Deny` statements but ignores their conditions, so with `DenyPlainHttp` in place it denies every request (`test_moto_applies_policy_denies_without_conditions`). The data-path tests therefore use a bucket without the policy, and the policy is tested with the evaluator. Lifecycle rules are stored by Moto but never run; the cost model is what shows their effect.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Exports moved to STANDARD_IA while they are still read | not caught: a valid rule since July 2026 (`test_an_early_move_to_standard_ia_is_accepted`) | keep them in STANDARD until the reads stop; IA charges per GB retrieved |
| Expired objects that are never deleted | "NewerNoncurrentVersions 3 keeps the last versions of every expired object forever" | `NoncurrentVersionExpiration` with `NoncurrentDays` alone on prefixes that expire |
| Leaving IA or GLACIER_IR before their minimum duration | "leaves STANDARD_IA after 15 d, billed for 30 d" | space transitions by the class minimum |
| Versioning without a noncurrent rule | "keeps every version forever" | `NoncurrentVersionExpiration` |
| Abandoned multipart uploads | "billed forever" | `AbortIncompleteMultipartUpload` on every bucket |
| `StringNotEquals` on the KMS key header without `Null` | uploads that use the default key are denied | add `"Null": {"...key-id": "false"}` |
| A delete with the wrong prefix | delete markers on top of every object | `undelete`; MFA delete or Object Lock for data that must survive an admin |
| Week-long presigned URLs pasted in tickets | `presign_get` refuses more than 1 h; the policy denies signatures older than 10 minutes | short URLs, generated on request |
| Expired delete markers piling up (every list call walks them) | rule `delete-markers` | `ExpiredObjectDeleteMarker: true` |

## Real-world notes

- **Request rates.** S3 serves at least 3,500 writes and 5,500 reads per second per prefix and scales further by splitting prefixes automatically; date-based prefixes (`exports/2026/12/18/`) spread a bulk reader.
- **Lifecycle runs once a day, asynchronously.** A rule applies to existing objects too, and the first run on a large bucket can take days and generate millions of transition requests ($0.02 per 1,000 to GLACIER_IR adds up at 100 million objects). Model it before you switch it on.
- **Replication is separate.** Cross-region replication needs versioning on both sides and its own IAM role, and replicas get their own lifecycle. Same-region replication is the usual answer for "a second copy in another account".
- **Inventory and Storage Lens** tell you what the lifecycle actually did; the cost model here tells you what it should do.
- **Terraform users** express the same JSON with `aws_s3_bucket_lifecycle_configuration` and friends (one resource per sub-configuration since AWS provider v4); the review rules apply unchanged.
