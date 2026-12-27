# Remote state and locking: S3 with a native lock file, proved with two concurrent applies

Author: Animesh Kumar Dubey

> Terraform 1.17.3 (the S3 lock file needs 1.11+), hashicorp/aws 6.8.0, Moto 5.2.7
> (`motoserver/moto:5.2.7`) as the AWS emulator, the AWS CLI image `amazon/aws-cli:2.44.3` to look
> inside the bucket. No AWS account. Run `make test` from inside this folder.

Builds on [01-plan-apply-and-state](../01-plan-apply-and-state/) (what the state file holds). Next:
[05-environments](../05-environments/) (one state per environment) and
[10-opentofu](../10-opentofu/) (encrypting the state itself). Related in engineering-tutorials:
[leader election](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/leader-election)
(the same "exactly one writer" problem, with leases and fencing).

![bootstrap creates the cdt-tfstate bucket with local state; network and app write state objects into it; engineer A's apply creates app/terraform.tfstate.tflock and engineer B's apply is refused with 412 or waits; app reads network's outputs with terraform_remote_state](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
sequenceDiagram
  participant A as engineer A (app)
  participant S3 as Moto S3 cdt-tfstate
  participant B as engineer B (app)
  A->>S3: PutObject app/terraform.tfstate.tflock (If-None-Match: *)
  S3-->>A: 200, lock held
  B->>S3: PutObject app/terraform.tfstate.tflock (If-None-Match: *)
  S3-->>B: 412 PreconditionFailed
  Note over B: -lock-timeout=0s: "Error acquiring the state lock"
  Note over B: -lock-timeout=180s: retry until...
  A->>S3: PutObject app/terraform.tfstate (new version)
  A->>S3: DeleteObject .tflock
  B->>S3: lock acquired, refresh: "No changes."
```

## The problem

Local state works for one person. The second person needs the same file, so it goes into Git or a
shared drive, and then two applies run at once: both read serial 7, both write serial 8, and the
second write silently drops what the first created. The resources still exist in the cloud, but no
state knows about them; the next plan tries to create them again and fails on a name clash, or
succeeds and you pay twice.

A remote backend fixes the "where": every run reads and writes one object. A **lock** fixes the
"when": only one run may hold the state at a time. Before Terraform 1.10 the S3 backend needed a
DynamoDB table for that; since 1.11 `use_lockfile = true` uses S3 itself. The lock is a conditional
write: `PutObject` of `<key>.tflock` with `If-None-Match: *`, which S3 (and Moto) refuse with
**412 PreconditionFailed** when the object exists. In this lesson's test the second apply is refused
within a second with `-lock-timeout=0s`, and with `-lock-timeout=180s` it waits about 45 s for the
first to finish, then plans `No changes.` instead of redoing the work.

## When to use it and when not to

**Use** a remote backend with locking for anything more than one person or one pipeline touches. Use
S3 with `use_lockfile` on AWS, the `gcs` backend on Google Cloud (locks natively), `azurerm` on Azure
(blob leases), or HCP Terraform / a TACOS product when you also want runs, policies and RBAC.

**Use `terraform_remote_state`** for a few stable values between configurations owned by the same
team. **Do not** use it across trust boundaries: reading outputs requires read access to the whole
state object, secrets included. Publish values to SSM Parameter Store, a service catalogue or
`tfe_outputs` instead.

**Do not** use `-lock=false` except to recover from a crashed run you have confirmed is dead, and
prefer `terraform force-unlock <ID>` with the ID from the error message.

## Requirements

**Functional (checked by the tests)**

* `bootstrap/` creates `cdt-tfstate` with versioning, AES256 encryption and a public access block, and
  keeps its own state local.
* `network/` and `app/` store state at `network/terraform.tfstate` and `app/terraform.tfstate`; no local
  `terraform.tfstate` exists after apply; `terraform state pull` returns the S3 copy.
* Two applies of `network` produce at least two object versions of its state.
* `app` builds a security group in the VPC whose ID it read from network's outputs, and sees 3 subnets.
* While A applies, `app/terraform.tfstate.tflock` exists; B with `-lock-timeout=0s` fails with
  `Error acquiring the state lock` and the lock info (`OperationTypeApply`); B with `-lock-timeout=180s`
  succeeds after A, with `No changes.`; afterwards the lock object is gone.

**Non-functional**

* No DynamoDB table (`dynamodb_table` is deprecated); `encrypt = true`; the endpoint and Moto's dummy
  credentials come from `-backend-config`, never from the backend block.
* The same configuration works against real AWS by passing a different `.tfbackend` file with no keys.

## How it works

**The backend block** (`network/backend.tf`) is a partial configuration:

```hcl
backend "s3" {
  bucket       = "cdt-tfstate"
  key          = "network/terraform.tfstate"
  region       = "us-east-1"
  use_lockfile = true        # lock = S3 object network/terraform.tfstate.tflock
  encrypt      = true
  use_path_style              = true   # Moto serves http://host:port/bucket/key
  skip_credentials_validation = true   # no STS call
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true   # no EC2 metadata lookup
}
```

`moto.s3.tfbackend` adds what changes per environment:

```hcl
endpoints  = { s3 = "http://localhost:5000" }
access_key = "test"      # Moto's dummy credentials
secret_key = "test"
```

`terraform init -backend-config=../moto.s3.tfbackend` merges the two. The tests write the same file
with Moto's random port.

**Bootstrap.** The bucket cannot hold the state of the apply that creates it, so `bootstrap/` keeps
local state (in real life: committed nowhere, applied once by an admin, or created by an account
vending process). Versioning is what makes the bucket a history: every apply is a new object version,
and a bad write can be rolled back by restoring the previous version.

**The lock.** Before reading state, every locking command (`plan`, `apply`, `destroy`, `import`,
`state mv`) writes `<key>.tflock` with a JSON body (ID, operation, who, version, created). Only one
writer can create it. The holder deletes it at the end; if the process is killed, the object stays
and `terraform force-unlock <ID>` removes it.

**Remote state data source** (`app/main.tf`):

```hcl
data "terraform_remote_state" "network" {
  backend = "s3"
  config  = { bucket = var.state_bucket, key = "network/terraform.tfstate", ... }
}
resource "aws_security_group" "app" {
  vpc_id = data.terraform_remote_state.network.outputs.vpc_id
}
```

**The slow step.** `terraform_data.slow_step` runs `sleep` in a `local-exec` provisioner and writes a
marker file while it does; the test waits for the marker, so it knows A holds the lock before starting B.
Provisioners run only when a resource is created, so `triggers_replace = var.apply_delay_seconds` replaces
the step whenever the delay changes; a plain `input` would update in place and never sleep.

| Engineer B runs | While A holds the lock | Result |
|---|---|---|
| `apply -lock-timeout=0s` | `PutObject .tflock` -> 412 | exit 1, "Error acquiring the state lock", lock info |
| `apply -lock-timeout=180s` | retries with backoff | waits ~45 s, then `No changes.` |
| `apply -lock=false` | no lock taken | both write; last write wins (do not) |

## Run it

| Target | What it does |
|---|---|
| `make moto-up` / `make moto-down` | start / remove Moto on `localhost:5000` |
| `make bootstrap network app` | create the bucket, then the two stacks with S3 state |
| `make lock-demo` | two applies of `app` at once; the second fails on the lock |
| `make destroy clean` | destroy app, network, bootstrap; remove local files |
| `make unit` / `make regression` / `make integration` / `make test` | the test levels (integration starts its own Moto) |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf04_config.py` | `fmt`, section rules; both stacks use `use_lockfile`, no DynamoDB, distinct keys, no endpoint or keys in the block; bootstrap has local state and a versioned, encrypted, private bucket; the `.tfbackend` holds only Moto's dummy keys; app reads network's key; every provider targets the emulator; `make lock-demo` waits for its first apply and can be repeated |
| regression | `tests/regression/test_tf04_golden.py` | inventory of bootstrap, network and app (offline) |
| integration | `tests/integration/test_tf04_remote_state_and_lock.py` | the whole flow against Moto: local bootstrap state, S3 state with no local copy, object versions, remote state read, the `.tflock` object while A applies, B refused at 0 s and served at 180 s with `No changes.`, lock gone, destroy in dependency order |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| Two concurrent applies | B is refused or waits on the `.tflock` object | always lock; set `-lock-timeout` in CI so queued pipelines wait instead of failing |
| Stale lock after a killed run | (manual) kill A mid-apply: the `.tflock` stays | `terraform force-unlock <ID>` after confirming the run is dead |
| Bad apply overwrote state | two network applies leave two versions | restore the previous object version, then `plan` |
| State readable by too many people | `terraform_remote_state` needs the whole object | bucket policy per key prefix; publish outputs elsewhere |
| Backend endpoint or keys in Git | unit test: none in the block | partial configuration with `-backend-config` files or env vars |
| Emulator semantics differ from AWS | Moto implements the conditional write; real S3 has since 2024 | run the same suite against a sandbox account before trusting a new backend feature |

## Real-world notes

* One bucket per organisation (or per account) with a key per configuration and environment is the
  common layout: `network/prod/terraform.tfstate`. Lock files sit next to each key.
* Bucket policies restrict who can write which prefix; CI roles get write access, humans read-only
  plus break-glass.
* Migrating from DynamoDB locking: enable `use_lockfile = true` alongside `dynamodb_table` for one
  release (both locks are taken), then remove the table.
* Large organisations split state by blast radius and rate of change: network rarely, apps daily.
  A 5,000-resource state can take 10 minutes to refresh; split it long before that.
