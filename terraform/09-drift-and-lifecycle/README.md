# Drift and lifecycle: what changed outside Terraform, and how Terraform may replace things

Author: Animesh Kumar Dubey

> Terraform 1.17.3 (`replace_triggered_by` needs 1.2+, `terraform_data` 1.4+), kreuzwerker/docker
> 3.6.2, hashicorp/local 2.5.3, the shared image `orders:dev` (`make image`). Needs a local Docker
> daemon. Run `make test` from inside this folder.

Builds on [01-plan-apply-and-state](../01-plan-apply-and-state/) (refresh compares state with reality)
and [08-import-and-moved-blocks](../08-import-and-moved-blocks/) (changing addresses safely). Next:
[10-opentofu](../10-opentofu/) (the same workflow with the open-source fork).

![docker update and a hand edit cause drift on the container and the config file; the container is replaced create-before-destroy and by trigger, the data volume is protected and the motd file ignores configuration changes](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  U[docker update --restart=no] -->|drift| C[docker_container.orders<br/>create_before_destroy<br/>replace_triggered_by]
  E[edit orders.conf] -->|drift| F[local_file.rendered_config]
  T[terraform_data.config_version] -->|replaces| C
  C -->|mounts /data| V[(docker_volume.data<br/>prevent_destroy)]
  D[new motd value] -->|ignored| M
  M[local_file.motd<br/>ignore_changes content]
```

## The problem

State is Terraform's memory of the last apply. Real objects keep changing: someone runs `docker
update` during an incident, edits a file on the host, or a console click changes a setting. That
difference is **drift**. A normal `plan` quietly includes it in its proposal ("update restart: no ->
unless-stopped"), so a reviewer cannot tell "what I changed" from "what changed under me".

The other half is **how** Terraform is allowed to change things. By default a replacement destroys
first and creates second (downtime), deletes data with the same calm as a temp file, overwrites values
operators set on purpose, and knows nothing about dependencies that are not attribute references. The
`lifecycle` block changes each of those defaults per resource.

## When to use it and when not to

| Tool | Use for | Not for |
|---|---|---|
| `plan -refresh-only` | seeing drift on its own; `apply -refresh-only` accepts it into state | fixing drift (a normal apply does that) |
| `create_before_destroy` | anything serving traffic; the new object must be able to coexist (unique name, no fixed port) | objects with fixed unique names (it fails on the clash) |
| `prevent_destroy` | stateful objects: volumes, databases, buckets with data | protection against deleting the resource block (then nothing protects it) |
| `ignore_changes` | attributes owned by someone else after creation (an operator, an autoscaler) | hiding a diff you do not understand; keeping a hand-edited `local_file` (see below) |
| `replace_triggered_by` | restarting on a change Terraform cannot see as an attribute reference | ordinary dependencies (use references) |

## Requirements

**Functional (checked by the tests)**

* After `docker update --restart=no` and a hand edit of `out/orders.conf`, `plan -refresh-only`
  reports `Objects have changed outside of Terraform`: the container as `update`, the file as
  `delete` (the local provider treats an edited file as gone).
* A normal apply converges both: restart policy `unless-stopped` again, the file rewritten, and the
  next plan says `No changes.`
* Changing `motd` gives `No changes.` (`ignore_changes = [content]`); after an edit of `out/motd.txt` on disk
  the plan creates the file again.
* `app_version=1.1.0`: the container's actions are `["create", "delete"]`; the new container answers
  `/version` with 1.1.0, the old one is gone, the volume's creation time is unchanged.
* `config_version=v2`: `terraform_data` is updated and the container replaced with
  `action_reason = replace_by_triggers`.
* `terraform destroy` fails with `Instance cannot be destroyed`, and so does a plan that renames the
  instance (it would replace the volume).

**Non-functional**: every lifecycle rule sits on exactly the resource the lesson names (unit test);
parallel runs use unique Docker names; the test releases the volume with `state rm` and removes it
by hand.

## How it works

```hcl
resource "docker_container" "orders" {
  name    = local.container_name      # includes app_version and config_version: old and new can coexist
  restart = "unless-stopped"
  ports { internal = 8080 }           # no fixed host port for the same reason

  lifecycle {
    create_before_destroy = true
    replace_triggered_by  = [terraform_data.config_version]
  }
}

resource "docker_volume" "data" {
  name = "${var.instance}-orders-data"
  lifecycle { prevent_destroy = true }
}
```

| Rule | Plan without it | Plan with it |
|---|---|---|
| `create_before_destroy` | `["delete", "create"]`: downtime | `["create", "delete"]` |
| `replace_triggered_by` | a resource that does not use the changed value itself stays as it is | container replaced, reason `replace_by_triggers` |
| `prevent_destroy` | volume and its data deleted | error, nothing happens |
| `ignore_changes = [content]` | file rewritten with the new message | `No changes.` |

In this lesson the container would be replaced on `config_version` even without the trigger: its name
carries the version too, because the old and the new container must have different names while both run,
and Docker's `name` forces a replacement. The trigger still decides the reason the plan gives. It is what
you need for a resource in which no argument changes.

`ignore_changes` compares the configuration with an object that is in the state. The local provider drops
a file from the state when its content was edited, so an edit of `out/motd.txt` is not kept: the next plan
creates the file again, with the content from the configuration. The rule protects an operator's change
only where the provider reads the changed attribute back, as it does for a tag or an instance count.

Drift is visible in the plan JSON under `resource_drift`, separately from `resource_changes`; the
tests read it with `tfkit.drift()`.

## Run it

| Target | What it does |
|---|---|
| `make image apply` | build `orders:dev` and apply (`INSTANCE=lesson09` by default) |
| `make drift refresh-only` | cause drift, then show it without proposing changes |
| `make converge` | normal apply: drift reverted |
| `make cbd` / `make trigger` | `app_version=1.1.0` / `config_version=v2` |
| `make protect` | `destroy`, which fails on purpose |
| `make release` | `state rm` the volume, destroy the rest, remove the volume by hand |
| `make unit` / `make regression` / `make integration` / `make test` | the pytest levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf09_config.py` | `fmt`, section rules; each lifecycle rule on its resource only; no fixed host port and a versioned name for create-before-destroy; config version is in the trigger and the name, not in the environment |
| regression | `tests/regression/test_tf09_golden.py` | inventory with lifecycle keys; the normalised default plan |
| integration | `tests/integration/test_tf09_drift_and_lifecycle.py` | drift detection and convergence; `ignore_changes` for a new value, and its limit for an edited file; create-before-destroy on a real container with the volume untouched; replacement by trigger; `prevent_destroy` on destroy and on a replacing rename |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| Drift hidden inside a normal plan | `-refresh-only` shows it on its own first | run a scheduled `plan -refresh-only -detailed-exitcode` and alert on exit code 2 |
| create_before_destroy with a fixed name or port | the name includes the version; no host port (unit test) | make names unique per version, or use `name_prefix` where the provider has it |
| `prevent_destroy` thought of as a backup | the protection is in the code; deleting the resource block removes it | backups and deletion protection on the real object too |
| `ignore_changes` that hides a real problem | only `content` of one file is ignored | ignore the narrowest attribute; never `all` without a comment |
| A restart that never happens because nothing references the config | `replace_triggered_by` on `terraform_data` | trigger on the object that carries the version |

## Real-world notes

* Many teams run `terraform plan -refresh-only -detailed-exitcode` nightly per workspace and open a
  ticket on exit code 2; the decision is then "revert" (normal apply) or "accept" (`apply
  -refresh-only` plus a code change).
* Managed databases and buckets usually carry both `prevent_destroy` and the cloud's own deletion
  protection, because a state file can be edited and a resource block deleted.
* For blue-green style swaps behind a load balancer, `create_before_destroy` plus a health check
  (a `postcondition` or a provider-side wait) avoids routing to a container that is not ready yet.
* Related in engineering-tutorials:
  [leader election](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/leader-election)
  (another case where two copies briefly coexisting must be designed for).
