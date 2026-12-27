# Terraform: plans, state, modules, policy and refactoring, tested without a cloud account

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/terraform.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/terraform.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/terraform--terraform-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/terraform.yml)

Author: Animesh Kumar Dubey

> Terraform 1.17.3, OpenTofu 1.13.2, tflint v0.66.0 (aws ruleset 0.39.0), Checkov 3.4.15, conftest
> v0.71.1, Moto 5.2.7. Providers pinned exactly in every root: hashicorp/local 2.5.3, hashicorp/random
> 3.7.2, hashicorp/aws 6.8.0, kreuzwerker/docker 3.6.2. Run one lesson with `make test` inside its
> folder, or the whole section from the repository root with `make test SECTION=terraform`. CI:
> [.github/workflows/terraform.yml](../.github/workflows/terraform.yml).

No lesson needs a cloud account or a secret. Resources are random values, local files, containers on
the local Docker daemon, and AWS resources in Moto (an AWS emulator in a container) with the dummy
credentials `test` / `test`. Lessons 02 and 09 run the shared `orders:dev` image
([apps/orders](../apps/orders/contract.md)).

| # | Lesson | What it proves |
|---|---|---|
| 01 | [plan-apply-and-state](01-plan-apply-and-state/) | Apply writes a state that `show -json` reads back; a second plan is empty; a saved plan goes stale after another apply; losing the state means Terraform plans to create everything again |
| 02 | [variables-outputs-and-for-each](02-variables-outputs-and-for-each/) | Removing a middle user replaces 2 `count` files but deletes 1 `for_each` file; `sensitive` hides values in plan and outputs but not in state; validation messages; dynamic blocks on a real container |
| 03 | [modules](03-modules/) | One module called three times with `for_each`, two versions side by side by path; upgrading one caller replaces only that site's pages |
| 04 | [remote-state-and-locking](04-remote-state-and-locking/) | S3 backend on Moto with `use_lockfile`: a second apply fails with `Error acquiring the state lock` while the first runs, then waits and succeeds; `terraform_remote_state` reads another state's outputs |
| 05 | [environments](05-environments/) | Directory-per-environment and workspaces build the same module; prod-only rules are enforced; a workspace guard refuses the wrong tfvars |
| 06 | [terraform-test](06-terraform-test/) | `terraform test` with `mock_provider aws`: 10 runs pass without credentials, a broken module fails exactly one run, and the mocked ARN and account match a real apply on Moto |
| 07 | [policy-and-linting](07-policy-and-linting/) | tflint, Checkov and conftest pass `good/` and catch every deliberate mistake in `bad/`; the real bad plan gives the same 7 OPA denials as the hand-written fixture |
| 08 | [import-and-moved-blocks](08-import-and-moved-blocks/) | Import blocks adopt 4 existing objects with 0 add and 0 destroy; moved blocks turn a 5-destroy refactor into renames with unchanged files; `removed` forgets without deleting |
| 09 | [drift-and-lifecycle](09-drift-and-lifecycle/) | `plan -refresh-only` reports drift from `docker update` and a hand edit; `create_before_destroy`, `replace_triggered_by`, `ignore_changes` and `prevent_destroy` on real containers and volumes |
| 10 | [opentofu](10-opentofu/) | Terraform and OpenTofu produce the same plan from the same files; OpenTofu encrypts state and plan at rest, Terraform writes the password in clear text |

## Test levels

| Level | Needs | Runs in CI job |
|---|---|---|
| unit | Python (python-hcl2 rule checks), `terraform fmt`, tflint, Docker for Checkov and conftest; `tofu fmt` in lesson 10 | `checks` |
| regression | inventories offline; plan goldens need `terraform init` (registry access), and Docker for the docker provider | `checks` |
| integration | registry access, Docker (containers, volumes, Moto, aws-cli), `tofu` for lesson 10 | `integration` |

The unit level checks the same rules in every lesson ([_lib/hclrules.py](_lib/hclrules.py)):
`required_version` everywhere; every provider used is in `required_providers`, pinned exactly
(`x.y.z`) in a root and as a floor (`>= x.y, < z.0`) in a reusable module; no provider blocks in
modules; every variable has a description, a type and (unless it is a bool) a validation block; every
output has a description; no credentials except Moto's `test`. Lesson 07's `bad/` folder breaks
these on purpose and is exempt.

Shared helpers are in [_lib/](_lib/): `tfkit.py` runs `terraform` or `tofu` in a throwaway copy of a
lesson, normalises plan JSON for golden files and starts Moto; `hclrules.py` parses HCL; `lintkit.py`
wraps tflint, Checkov and conftest. A plan golden that no longer matches prints a unified diff, and
in CI the actual file is uploaded as the `terraform-golden-actual` artifact.

## Lock files

`.terraform.lock.hcl` records the provider versions **and the checksums** that `init` accepted. In a
real repository you commit it: it makes every machine and CI run use byte-identical providers and
detects a tampered download. This repository does not commit lock files, because they cannot be
generated reproducibly here, and an incomplete lock file (missing the platforms CI uses) fails `init`
on those platforms. The exact `version = "x.y.z"` pins in every root give the same versions; what is
lost is the checksum check.

For your own projects:

* Commit `.terraform.lock.hcl` next to every root configuration (not in modules).
* Generate it for every platform your team and CI use:
  `terraform providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_arm64 -platform=windows_amd64`.
* Upgrade deliberately with `terraform init -upgrade`, review the diff of the lock file, and commit it
  in the same pull request as the version change.
* OpenTofu writes its own checksums (registry.opentofu.org); keep one tool per directory, or one lock
  file per tool.
* With `TF_PLUGIN_CACHE_DIR`, also set `TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE=1` only where
  no lock file is committed (as in these tests); with a committed lock file, leave it unset.

## Running locally

* `terraform` 1.17.3 on PATH (and `tofu` 1.13.2 for lesson 10), Docker, Python with
  `requirements-dev.txt`.
* Without registry access the tests that need `init` skip locally (they fail in CI instead).
* Lessons 02, 08 (import part) and 09 use the local Docker daemon; the tests of lessons 04,
  06 and 07 start Moto themselves, and lessons 04 and 06 also have `make moto-up`.
