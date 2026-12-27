# Environments: a folder per environment versus workspaces, with the same module and a guard against the wrong tfvars

Author: Animesh Kumar Dubey

> Terraform 1.17.3, hashicorp/local 2.5.3, hashicorp/random 3.7.2. Run `make test` from inside
> this folder.

Builds on [03-modules](../03-modules/) (one module, several callers) and
[04-remote-state-and-locking](../04-remote-state-and-locking/) (one state per key). Next:
[06-terraform-test](../06-terraform-test/) (testing the module's rules without any environment) and
[07-policy-and-linting](../07-policy-and-linting/) (rules every environment's plan must pass).

![A folder per environment (envs/dev, envs/prod) and a workspaces configuration both call modules/service; the workspaces path adds a precondition guard and keeps states in terraform.tfstate.d/dev and prod](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph Folders[Folder per environment]
    D[envs/dev/main.tf<br/>replicas 1] --> SD[(envs/dev/terraform.tfstate)]
    P[envs/prod/main.tf<br/>replicas 3 + runbook] --> SP[(envs/prod/terraform.tfstate)]
  end
  subgraph WS[Workspaces]
    W[workspaces/main.tf] -->|workspace dev + env/dev.tfvars| WD[(tfstate.d/dev)]
    W -->|workspace prod + env/prod.tfvars| WP[(tfstate.d/prod)]
    G{{guard: workspace == environment}} -.-> W
  end
  D --> M[modules/service]
  P --> M
  W --> M
```

## The problem

Every team needs at least two copies of the same infrastructure: one to try changes in, one that
customers use. Both copies must come from the same code (or "works in dev" means nothing), each must
have its own state (or `destroy` in dev deletes prod), and the differences (sizes, counts, prod-only
alerting) must be explicit and reviewable.

Terraform offers two shapes and both fail in known ways:

* **A folder per environment** (`envs/dev`, `envs/prod`) calls a shared module with literal values. It is
  obvious which state you are in (`cd envs/prod`), and prod-only resources are plain blocks. It drifts:
  someone bumps a provider in `envs/dev` and forgets `envs/prod`. The unit test here fails if the pins differ.
* **Workspaces** keep one folder and one state per workspace (`terraform.tfstate.d/<name>/`). There is one
  code path, but the environment is invisible state of your shell: `terraform workspace select prod`
  followed by `-var-file=env/dev.tfvars` applies dev sizes to prod. The guard in this lesson turns that
  into a plan error: `Workspace "prod" does not match environment "dev" from the tfvars file.`

## When to use it and when not to

| | Folder per environment | Workspaces (CLI) |
|---|---|---|
| Which environment am I in? | the path | `terraform workspace show` (easy to forget) |
| Environment-only resources | a plain resource in that folder | `count = var.environment == "prod" ? 1 : 0`, everywhere |
| Different backends or accounts per env | natural (one backend block each) | one backend for all workspaces; keys differ by prefix |
| Code duplication | small wiring files per env | none |
| Version drift between envs | possible (test it) | impossible |
| Good for | long-lived environments with different owners, accounts or approval rules | many short-lived copies of the same thing (per pull request, per developer) |

**Use folders** for dev/staging/prod with separate accounts and approvals (most companies). **Use
workspaces** for ephemeral copies that are identical by design, with a guard like this one. **Do not**
use workspaces to separate environments that need different credentials: they share one backend
configuration, so whoever can write dev's state can write prod's.

## Requirements

**Functional (checked by the tests)**

* dev: 1 instance, `small`, `debug`; prod: 3 instances, `large`, `warn`, plus a runbook file. The same
  values in both layouts (`envs/<env>/main.tf` and `workspaces/env/<env>.tfvars`).
* Each environment has its own state; destroying dev leaves prod's state byte-for-byte unchanged and its
  plan empty.
* prod with 1 replica or `debug` logging fails validation in the module (cross-variable validation).
* In the workspaces layout, the `default` workspace and a workspace/tfvars mismatch fail at plan time, and a
  `destroy` with the wrong tfvars is refused too.
* For the same environment, both layouts plan exactly the same `module.service` resources.

**Non-functional**

* Every environment pins identical provider versions; both layouts call the same module.
* Plans are reproducible (four golden files: two layouts x two environments).

## How it works

**The module carries the rules**, so they hold in every layout (`dir-per-env/modules/service/variables.tf`):

```hcl
variable "replicas" {
  validation {
    condition     = var.environment != "prod" || var.replicas >= 2   # cross-variable, Terraform 1.9+
    error_message = "prod needs at least 2 replicas."
  }
}
```

**Folder per environment** (`dir-per-env/envs/prod/main.tf`): values are code, and a prod-only resource is
just a resource:

```hcl
module "service" {
  source        = "../../modules/service"
  environment   = "prod"
  replicas      = 3
  instance_size = "large"
  log_level     = "warn"
}
resource "local_file" "runbook" { ... }
```

**Workspaces** (`workspaces/main.tf`): one configuration; the values come from `env/<workspace>.tfvars`;
the guard compares the two. When they differ the plan fails and nothing is applied (the file from
`plan -out` is still written, but marked as errored, and `apply` refuses it):

```hcl
resource "terraform_data" "workspace_guard" {
  input = terraform.workspace
  lifecycle {
    precondition {
      condition     = terraform.workspace == var.environment
      error_message = "Workspace \"${terraform.workspace}\" does not match environment \"${var.environment}\" from the tfvars file."
    }
  }
}
```

A precondition is part of a resource's plan, and `terraform destroy` does not evaluate it: with the guard
alone, `destroy -var-file=env/dev.tfvars` in the `prod` workspace deletes prod. Variable validations do
run for a destroy, so `workspaces/variables.tf` repeats the rule there, with the same message:

```hcl
variable "environment" {
  validation {
    condition     = var.environment == terraform.workspace
    error_message = "Workspace \"${terraform.workspace}\" does not match environment \"${var.environment}\" from the tfvars file."
  }
}
```

| Step (workspaces) | Result |
|---|---|
| `plan -var-file=env/dev.tfvars` in `default` | error: `Workspace "default" does not match environment "dev"` |
| `workspace new dev`, apply dev.tfvars | 1 instance, state in `terraform.tfstate.d/dev/` |
| `workspace new prod`, apply prod.tfvars | 3 instances + runbook, state in `terraform.tfstate.d/prod/` |
| in prod, `plan` or `destroy` with `-var-file=env/dev.tfvars` | error: `Workspace "prod" does not match environment "dev"` |

## Run it

| Target | What it does |
|---|---|
| `make folder-apply ENV=prod` | init and apply `dir-per-env/envs/prod` |
| `make ws-apply ENV=dev` | select or create the `dev` workspace, apply with `env/dev.tfvars` |
| `make folder-destroy ENV=...` / `make ws-destroy ENV=...` | destroy one environment |
| `make clean` | remove every `.terraform/`, state and `out/` |
| `make unit` / `make regression` / `make integration` / `make test` | the test levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf05_config.py` | `fmt`, section rules; identical pins in `envs/dev`, `envs/prod` and `workspaces`; both layouts use the same module; tfvars set every variable and equal the folder values; prod values meet prod rules; the guard condition, in the precondition and in the validation; cross-variable validation in the module |
| regression | `tests/regression/test_tf05_golden.py` | inventory; four normalised plans (folder dev/prod, workspace dev/prod); identical `module.service` plans across layouts |
| integration | `tests/integration/test_tf05_environments.py` | separate states, 1 vs 3 instances, prod summary and runbook, destroying dev leaves prod untouched; prod rules reject 1 replica and debug; workspaces: default refused, two states under `terraform.tfstate.d`, prod workspace with dev tfvars refused, both destroyed; a destroy of prod with dev tfvars refused with its state unchanged |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| Wrong tfvars for the selected workspace | the guard fails the plan, the validation also fails a destroy | compare `terraform.workspace` with an input, in a precondition and in a variable validation |
| Applying in the `default` workspace | the guard fails the plan | never use `default` for an environment |
| Provider or module drift between env folders | unit test compares pins | one shared `versions.tf` source (Renovate groups, or a symlink) and a test |
| prod configured like dev | module validation rejects 1 replica and debug | put environment rules in the module, not in each caller |
| `destroy` in the wrong environment | separate states: dev's destroy cannot see prod | separate backends or accounts per environment in real life; CI-only applies to prod |

## Real-world notes

* The most common layout at scale is a folder per environment (often per account and region:
  `live/prod/eu-west-1/service/`) calling versioned modules, with Terragrunt or a small wrapper
  generating backend blocks.
* Promotion is a pull request that changes the module version (or the values) in `envs/staging`, then in
  `envs/prod`; the same commit is never applied to both at once.
* HCP Terraform "workspaces" are a different thing: a remote run environment with its own state,
  variables and permissions, closer to a folder per environment than to CLI workspaces.
* Per-pull-request environments are where CLI workspaces shine: `terraform workspace new pr-1234`, apply,
  test, destroy, `workspace delete`.
