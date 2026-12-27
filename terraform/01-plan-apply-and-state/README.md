# Plan, apply and the state file: what Terraform remembers and why losing it recreates everything

Author: Animesh Kumar Dubey

> Terraform 1.17.3, hashicorp/local 2.5.3, hashicorp/random 3.7.2. No cloud account: the
> resources are random values and a file on disk. Run `make test` from inside this folder
> (`init`, `plan` and `apply` need registry.terraform.io; without it those tests skip locally).

Next: [02-variables-outputs-and-for-each](../02-variables-outputs-and-for-each/) (inputs, `count`
versus `for_each`), [04-remote-state-and-locking](../04-remote-state-and-locking/) (the same state
file, moved to S3 with a lock), [09-drift-and-lifecycle](../09-drift-and-lifecycle/) (when the
world changes behind the state's back). Related in engineering-tutorials:
[idempotency keys](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/idempotency-keys)
(the same "apply twice, change once" property, for APIs).

![Plan, apply and the state file: main.tf and variables.tf feed terraform plan -out=tfplan, apply runs the saved plan in graph order and writes terraform.tfstate (version 4, lineage, serial) and out/inventory.json](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) by `tools/render_diagrams.py` ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  CFG[main.tf + variables.tf] -->|desired| PLAN[terraform plan -out=tfplan]
  ST[(terraform.tfstate)] -->|what exists| PLAN
  PLAN --> APPLY[terraform apply tfplan]
  APPLY -->|random_pet, random_id| ST
  APPLY -->|local_file| F[out/inventory.json]
  APPLY -->|serial grows, same lineage| ST
```

## The problem

Terraform is declarative: you write what should exist, it works out the calls. To do that it must
know what it created last time, because the configuration only says "one random server name", not
*which* one. That memory is the **state file**. Three things go wrong when people treat it as a
cache:

* **Lost state recreates everything.** Delete `terraform.tfstate` and the next plan in this lesson
  says `3 to add` for resources that already exist. With real infrastructure that is a second VPC,
  a second database, or a name clash that fails halfway through.
* **Plans that are not the apply.** `terraform apply` without a saved plan plans again; if anything
  changed in between (a colleague's apply, a provider default), you approve one diff and get another.
  `plan -out=tfplan` then `apply tfplan` applies exactly what was reviewed.
* **Secrets in clear text.** State stores every attribute of every resource, including passwords and
  private keys. It has to live somewhere access-controlled (lesson 04) or encrypted (lesson 10), never in Git.

## When to use it and when not to

**Use the plan/apply loop and local state** to learn, for throwaway sandboxes, and for configs that
only one person ever applies from one machine (a laptop bootstrap, a demo).

**Do not use local state** for anything a team shares or a pipeline applies: two people, two state
files, two versions of the truth. Move it to a remote backend with locking (lesson 04) before the
second person touches it.

**Do not hand-edit state.** Use `terraform state mv/rm`, `import` and `moved` blocks (lesson 08); a hand
edit that breaks a dependency or a serial is only noticed at the next apply.

## Requirements

**Functional (checked by the tests)**

* Three resources: `random_pet.server` (prefix `orders`, two words), `random_id.build` (4 bytes,
  8 hex characters) and `local_file.inventory` whose JSON content is built from both.
* `environment` accepts only `dev`, `staging` and `prod`; anything else fails at plan time with the
  validation message.
* A saved plan applies exactly its three creates; a second plan with no input change is empty
  (`-detailed-exitcode` 0).
* Changing `environment` replaces only the file; the random values (and so the server name) survive.

**Non-functional**

* Providers pinned exactly; `terraform fmt` clean; every variable described, typed and validated.
* State never committed (`.gitignore` covers `*.tfstate`, `*.tfstate.*`, `.terraform/`).
* Deterministic regression: the normalised plan is byte-for-byte the golden file on every run.

## How it works

`versions.tf` pins Terraform and the providers. There is no lock file in this repository (the
providers are downloaded fresh in CI), so the exact version **is** the pin:

```hcl
required_version = ">= 1.11, < 2.0"
local  = { source = "hashicorp/local",  version = "2.5.3" }
random = { source = "hashicorp/random", version = "3.7.2" }
```

`main.tf` has one dependency chain. The file's content references both random resources, so
Terraform's graph creates them first; at plan time the content is `(known after apply)`:

```hcl
resource "local_file" "inventory" {
  filename        = "${path.module}/out/inventory.json"
  file_permission = "0644"
  content = jsonencode({
    environment = var.environment
    server      = random_pet.server.id   # only known after random_pet is created
    build       = random_id.build.hex
  })
}
```

**The state file** (`terraform.tfstate`, JSON) after the first apply:

| Field | Value in this lesson | Meaning |
|---|---|---|
| `version` | `4` | state format version (not your serial) |
| `terraform_version` | `1.17.3` | the binary that last wrote it; a note, not a gate: an older binary (0.14 or later) still reads the file while the format stays 4 |
| `lineage` | a UUID, fixed for life | identifies *this* state; a backend refuses to overwrite a different lineage |
| `serial` | 4: +1 for every write, and one apply writes several times (after each resource that finishes) | lets a backend reject a stale write |
| `resources[]` | 3 entries, with `provider` and every attribute | the memory: `random_pet.server.id` lives only here |

Read it with `terraform show -json` (stable, documented) rather than parsing the file directly; the
integration test checks that both agree.

**What `local_file` does on change.** Every attribute of `local_file` forces replacement, so a new
`environment` means `delete, create` for the file and nothing for the random resources. Their values
are in state and the configuration that produced them did not change.

## Run it

| Target | What it does |
|---|---|
| `make init plan` | `terraform init`, then `plan -out=tfplan` (3 to add) |
| `make apply` | `terraform apply tfplan`: exactly the saved plan |
| `make show` / `make state` | `show -json`, `state list`, `state show random_pet.server` |
| `make destroy clean` | destroy, then remove `.terraform/`, `out/`, state and plan |
| `make unit` / `make regression` / `make integration` | one test level; `make test` runs all three |
| `make golden` | rewrite the golden files after a deliberate change (review the diff) |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf01_config.py` | `fmt` clean; section rules (exact pins, described and validated variables, no credentials); the file depends on both random values; state is git-ignored |
| regression | `tests/regression/test_tf01_golden.py` | what the config declares (offline golden); the normalised first plan (3 creates, known values `filename`, `file_permission`, `length`, `prefix`, `byte_length`) |
| integration | `tests/integration/test_tf01_apply_and_state.py` | plan writes no state; applying the saved plan writes a file that matches the outputs; state format 4, lineage stable, serial grows, backup written; empty second plan; `environment=staging` replaces only the file; without state the plan says `3 to add`; destroy empties state and keeps the lineage; `environment=qa` fails with the validation message; a saved plan made before another apply is refused as stale |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| State deleted or lost | step 7 of the integration test: `3 to add, 0 to change` for existing resources | remote backend with versioning (lesson 04); `terraform import` to adopt what exists (lesson 08) |
| Approving one plan, applying another | `test_a_stale_saved_plan_is_refused`: a plan saved before another apply is rejected with "Saved plan is stale" | always `plan -out`, review, `apply <file>` in CI |
| Secrets readable by anyone with the state | `state show` prints every attribute | restrict the backend, encrypt state (lesson 10), mark outputs `sensitive` (lesson 02) |
| Bad input reaching the provider | `environment=qa` fails at plan time | `validation` blocks on every variable |
| Two people applying with two local states | (lesson 04) | remote state plus a lock |

## Real-world notes

* Most teams never run `apply` on a laptop against shared environments: CI plans on the pull request,
  posts the plan, and applies the **saved** plan after merge. The saved plan is an artifact; it
  contains the same secrets as state, so treat it like state.
* `terraform show -json` is the integration point for every policy tool (lesson 07) and for drift
  reports (lesson 09). Its format has a `format_version` and is stable across minor releases.
* Keep state small. One state per blast radius (network, data, app) is easier to plan, faster to
  refresh (a 3,000-resource state takes minutes to plan) and safer to break (lesson 04, lesson 05).
* `terraform.tfstate.backup` is only the state from before the last apply that changed something; it is
  not a history. A bucket with object versioning keeps every state that was written to it.
