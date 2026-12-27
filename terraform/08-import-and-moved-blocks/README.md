# Import and moved blocks: adopt existing objects and refactor code without destroying anything

Author: Animesh Kumar Dubey

> Terraform 1.17.3 (`import` blocks need 1.5+, `for_each` on import and `removed` need 1.7+),
> kreuzwerker/docker 3.6.2, hashicorp/random 3.7.2, hashicorp/local 2.5.3. The import part needs a
> local Docker daemon. Run `make test` from inside this folder.

Builds on [01-plan-apply-and-state](../01-plan-apply-and-state/) (state maps addresses to real
objects) and [03-modules](../03-modules/) (addresses inside modules). Next:
[09-drift-and-lifecycle](../09-drift-and-lifecycle/) (when the real object changes behind
Terraform's back).

![Hand-made volumes and a script's shard number are adopted by import blocks; a v1 configuration's state is renamed to v2's addresses by moved blocks, and one object is forgotten by a removed block](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  H[docker volume create<br/>by hand] -->|import block| I[docker_volume.legacy<br/>docker_volume.extra]
  S[shard 15] -->|import 15,1,50| R[random_integer.shard]
  V1[v1 state<br/>random_pet.name<br/>config 0 and 1<br/>readme] -->|moved| V2[v2 addresses<br/>random_pet.service_name<br/>config blue and green<br/>module.docs]
  V1 -->|removed, destroy = false| F[legacy_note<br/>forgotten, file kept]
```

## The problem

Terraform identifies everything by its **address** (`local_file.config[0]`). Two everyday situations
break that mapping:

1. **The object exists, but not in state.** Someone created it by hand, another tool made it, or
   the state was lost. A plain `apply` tries to create a second one (and fails on the name clash or,
   worse, succeeds).
2. **The object is in state, but its address changes.** Renaming a resource, switching `count` to
   `for_each` or moving code into a module looks to Terraform like "delete the old address, create
   the new one". For a volume, a database or a DNS record that is an outage or data loss.

`terraform import` and `terraform state mv` fix both, but they are commands one person types
against shared state, outside review. **`import`**, **`moved`** and **`removed`** blocks are the same
operations written as code: they show up in `plan`, go through a pull request and run once in the
pipeline.

## When to use it and when not to

| Block | Use for | Not for |
|---|---|---|
| `import` | adopting existing objects; one block per object, or `for_each` over a list | creating objects (it never creates); objects another state still manages |
| `plan -generate-config-out` | a first draft of the resource block for an imported object | the final code: review and trim it like any generated code |
| `moved` | renames, `count` -> `for_each`, moving into or between modules | changing the resource type, unless the new type's provider supports that move (Terraform 1.8+; otherwise `removed` + `import`), or moving between states |
| `removed` with `destroy = false` | handing an object to another state or leaving it unmanaged | deleting the object (just delete the resource block) |
| CLI `import` / `state mv` | emergencies, one-off local fixes | anything a team should review |

## Requirements

**Functional (checked by the tests)**

* Three hand-made volumes and a shard number are imported: `Plan: 4 to import, 0 to add, 0 to change,
  0 to destroy.`; every imported resource has `importing` in the plan JSON and the action `no-op`.
* After the import the data inside the volume is unchanged and the next plan says `No changes.`
* `plan -generate-config-out` writes a `docker_volume` block for an import block that has none.
* v2 over v1's state: 4 resources have a `previous_address`, `legacy_note` is `forget`, nothing is
  created or destroyed, the random pet name is the same, and no file's modification time changes.
* The same v2 code without `refactor.tf` would destroy 5 objects and create 4 (the counter-proof).
* Once applied, `refactor.tf` can be deleted from a root configuration and the plan stays empty.

**Non-functional**: v1 and v2 compute identical attribute values (a unit test compares the
expressions), every v1 address has exactly one destination in v2, and every import block targets a
declared resource.

## How it works

**Import blocks** (`import/main.tf`) sit next to a resource block that describes the object exactly
as it exists; the id format is provider-specific (a volume's name, `result,min,max` for
`random_integer`):

```hcl
resource "docker_volume" "extra" {
  for_each = var.extra_volumes
  name     = each.value
}

import {
  for_each = var.extra_volumes
  to       = docker_volume.extra[each.key]
  id       = each.value
}
```

If the configuration differs from the real object, the plan shows "will be imported" **and** an
update or a replacement; a reviewer sees that before anything happens.

**Moved and removed blocks** (`refactor/v2/refactor.tf`):

```hcl
moved {
  from = local_file.config[0]
  to   = local_file.config["blue"]
}

moved {
  from = local_file.readme
  to   = module.docs.local_file.this
}

removed {
  from = local_file.legacy_note
  lifecycle {
    destroy = false
  }
}
```

v2 writes the same file names and contents as v1 (the module receives v1's path), so the only
difference Terraform sees is the address. The plan text says `has moved to` and `will no longer be
managed by Terraform`.

| v1 address | v2 address | Plan action |
|---|---|---|
| `random_pet.name` | `random_pet.service_name` | no-op, moved |
| `local_file.config[0]` / `[1]` | `local_file.config["blue"]` / `["green"]` | no-op, moved |
| `local_file.readme` | `module.docs.local_file.this` | no-op, moved |
| `local_file.legacy_note` | (none) | forget |

## Run it

| Target | What it does |
|---|---|
| `make legacy import-plan import-apply` | create `cdt-legacy-data` by hand, plan the import, apply it |
| `make generate` | let Terraform write the resource block for an import (in `.work/generate`) |
| `make refactor-v1 refactor-v2` | apply v1 in `.work/refactor`, swap in v2's files, plan the moves |
| `make clean` | destroy the import example, remove the volume and `.work/` |
| `make unit` / `make regression` / `make integration` / `make test` | the pytest levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf08_config.py` | `fmt`, section rules; every v1 address moved or removed exactly once; positions map to the default colours; v1 and v2 compute identical values; every import targets a declared resource; the `random_integer` id matches its bounds |
| regression | `tests/regression/test_tf08_golden.py` | inventory; the v2-over-v1 plan (addresses, actions, previous addresses) |
| integration | `tests/integration/test_tf08_import_and_moves.py` | import of 4 objects with 0 add/destroy and the volume data intact; `-generate-config-out`; moves with the counter-proof, unchanged pet name and file times, empty plan after deleting the blocks, forgotten file survives `destroy` |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| Refactor without `moved` | the counter-proof plan: 5 destroys, 4 creates | add a `moved` block per address; check the plan has 0 to destroy |
| `moved` for `count` -> `for_each` with the wrong order | positions are mapped to keys explicitly; a unit test checks the default order | write one block per position; check `previous_address` in the plan |
| Import with a configuration that does not match | the volume block has only `name`; anything else would show a replacement | plan first; adjust the block until the plan is a pure import |
| The same object imported into two states | not possible to detect here | one owner per object; `removed` in one state before `import` in another |
| Deleting `moved` blocks from a published module too early | the test deletes them only in a root configuration | keep them in modules for at least a major version |

## Real-world notes

* Migrations from hand-made infrastructure usually run in batches: generate config for one service,
  tidy it, plan until it is a pure import, merge, repeat.
* Moving a resource between two states is `removed { lifecycle { destroy = false } }` in the old state
  and an `import` block in the new one, in two pull requests applied in that order.
* `terraform plan -json | jq 'select(.type=="planned_change") | .change.action'` is a quick gate for
  "no destroys" in a refactor pull request.
* Related in engineering-tutorials:
  [strangler fig](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/strangler-fig)
  (replacing a system piece by piece without a big-bang rewrite).
