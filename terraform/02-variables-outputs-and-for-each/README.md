# Variables, outputs, count and for_each: inputs that fail early and addresses that do not shift

Author: Animesh Kumar Dubey

> Terraform 1.17.3, hashicorp/local 2.5.3, kreuzwerker/docker 3.6.2, Docker and the shared
> `orders:dev` image for the container test. Run `make test` from inside this folder.

Builds on [01-plan-apply-and-state](../01-plan-apply-and-state/) (state, saved plans). Next:
[03-modules](../03-modules/) (the same inputs and outputs, as a module's interface) and
[08-import-and-moved-blocks](../08-import-and-moved-blocks/) (moving `count` to `for_each` without
destroying anything).

![Inputs (users, a sensitive api_token, container_ports) are expanded by count, for_each and dynamic blocks into files, a 0600 token file and a labelled orders container](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  U["var.users = [alice, bob, carol]"] --> C["count: [0] [1] [2]"]
  U --> L["local.users_by_name"] --> E["for_each: [alice] [bob] [carol]"]
  T["var.api_token (sensitive)"] --> S["local_sensitive_file 0600"]
  P["var.container_ports"] --> D["dynamic ports"]
  M["merge(common_labels, extra_labels)"] --> DL["dynamic labels"]
  D --> K["docker_container.orders[0..1]"]
  DL --> K
```

## The problem

`count` addresses instances by position. With `users = ["alice", "bob", "carol"]` the files are
`by_count[0]`, `[1]`, `[2]`. Remove `bob` and `carol` slides from index 2 to index 1: Terraform
**replaces** `[1]` (its content changes from `bob` to `carol`) and **destroys** `[2]`. Two resources
touched to remove one. With 200 security group rules or 50 IAM users in a list, deleting the first
entry plans 199 replacements, and for anything stateful (a disk, a DNS record people resolve, a
user with access keys) replacement means an outage.

`for_each` addresses instances by key: removing `bob` destroys `by_each["bob"]` and nothing else.
The integration test proves both numbers.

Inputs are the other half: without types and validation, a typo (`environment = "prd"`) reaches
the provider and fails halfway through an apply, or worse, succeeds. And `sensitive = true` hides a
value from the plan, which people read as "encrypted"; it is not, and the test shows the token in
clear text in the state file.

## When to use it and when not to

| Use | When | Not when |
|---|---|---|
| `for_each` over a map or set | a collection whose members have a stable identity (users, buckets, rules) | the keys are only known after apply (`for_each` keys must be known at plan time) |
| `count` | an on/off switch (`var.enabled ? 1 : 0`) or N identical, interchangeable copies | a list whose order can change |
| `dynamic` blocks | the number of nested blocks comes from input (ports, ingress rules, labels) | a fixed set of blocks; write them out, it reads better |
| `sensitive = true` | to keep a value out of plan output and logs | as protection for the value at rest; use an encrypted backend (lessons 04, 10) |
| `locals` | a value used more than once, or a name for a non-obvious expression | to hide a one-off literal behind an indirection |

## Requirements

**Functional (checked by the tests)**

* `users` must be unique and lower-case; `api_token` at least 16 characters with no default;
  `environment` one of dev, staging, prod; label keys lower-case. Each failure names the rule.
* Removing `bob` from three users plans exactly: `by_count[1]` replace, `by_count[2]` delete,
  `by_each["bob"]` delete.
* The token never appears in plan output (`(sensitive value)`), shows as `<sensitive>` in
  `terraform output`, is revealed by `output -json`, is in clear text in the state, and is written to a
  file with mode `0600`.
* With `enable_container = true`, a container `orders-<environment>` runs with one published port per
  `container_ports` entry (a random host port when `external` is null) and the merged labels; setting
  it to false plans one delete and nothing else.

**Non-functional**: exact provider pins, `fmt` clean, every variable described and validated
(booleans excepted), reproducible plan golden with the token redacted.

## How it works

`variables.tf` uses the type system to reject input before any provider is called:

```hcl
variable "users" {
  type = list(string)
  validation {
    condition     = length(var.users) == length(distinct(var.users))
    error_message = "users must not contain duplicates (for_each keys must be unique)."
  }
}
variable "container_ports" {
  type = list(object({
    internal = number
    external = optional(number)   # missing -> null -> Docker picks a host port
  }))
}
```

`main.tf` builds the same files twice. The only difference is how instances are addressed:

```hcl
resource "local_file" "by_count" {
  count    = length(var.users)
  filename = "${path.module}/out/count/${count.index}.txt"    # address: by_count[1]
  content  = var.users[count.index]
}
resource "local_file" "by_each" {
  for_each = local.users_by_name                              # { alice = {...}, bob = {...} }
  filename = "${path.module}/out/each/${each.key}.txt"        # address: by_each["bob"]
  content  = each.value.home
}
```

The container uses `count` the right way, as a switch, and `dynamic` blocks for ports and labels:

```hcl
resource "docker_container" "orders" {
  count = var.enable_container ? 1 : 0
  dynamic "labels" {
    for_each = local.common_labels            # merge({app, environment, managed-by}, var.extra_labels)
    content {
      label = labels.key
      value = labels.value
    }
  }
}
```

`outputs.tf` reads instances back with `for` expressions (`{ for user, f in local_file.by_each : user => f.filename }`)
and `one(docker_container.orders[*].name)`, which is the name or `null` when the count is 0.

| Removing `bob` from `[alice, bob, carol]` | count | for_each |
|---|---|---|
| resources destroyed | 1 (`[2]`) | 1 (`["bob"]`) |
| resources replaced | 1 (`[1]`: bob -> carol) | 0 |
| total touched | 2 | 1 |
| removing the first of N | N-1 replaced + 1 destroyed | 1 destroyed |

## Run it

| Target | What it does |
|---|---|
| `make apply` | three users, the token file, no container |
| `make shift-plan` | plan the removal of `bob`: see 2 changes for count, 1 for for_each |
| `make destroy clean` | remove everything, including `.terraform/` and state |
| `make unit` / `make regression` / `make integration` / `make test` | the test levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf02_config.py` | `fmt` and section rules; `count` uses `count.index`, `for_each` uses a local map; duplicates rejected by validation; token sensitive without default, output sensitive, file 0600; dynamic `ports` and `labels`; `optional(number)` for the external port |
| regression | `tests/regression/test_tf02_golden.py` | inventory (offline); the normalised dev plan: 3 + 3 files, token file content `(sensitive)`, container env and name in clear, sensitive variable redacted |
| integration | `tests/integration/test_tf02_count_for_each_sensitive_dynamic.py` | the exact index-shift plan; token hidden in plan, `<sensitive>` in output, clear in state, file mode 0600; validation messages for duplicates and a short token; a real container with merged labels, a random host port answering `/version` with `staging`, and `enable_container=false` planning one delete |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| Index shift destroys and recreates | the count half of the shift test | `for_each` with stable keys; migrate with `moved` blocks (lesson 08) |
| `for_each` keys unknown at plan time | (not in the config: an error, not a plan) | key by input values (names), never by computed IDs |
| Duplicate keys | `users = [alice, alice]` fails validation, not inside `for_each` | validate uniqueness on the variable, with a message |
| Secret in state | the token is in `terraform.tfstate` | encrypted backend with access control; ephemeral values and write-only arguments where the provider supports them |
| `optional()` default surprises | `external = null` lets Docker choose a port | give optional attributes an explicit default (`optional(number, 8080)`) when null is not what you want |

## Real-world notes

* Teams treat a `count` over a list in a code review as a smell unless the list is append-only. The
  usual migration is `for_each = toset(var.list)` plus one `moved` block per element (lesson 08).
* Keys are part of the API: renaming a `for_each` key is a destroy and create unless you add a `moved` block.
* `sensitive` propagates: anything derived from a sensitive value is sensitive too, which is why
  `nonsensitive()` exists for values you have reasoned about (a hash, a length).
* Validation can reference other variables since Terraform 1.9; keep cross-variable rules in
  `validation` and resource-level rules in `precondition` (lesson 05).
