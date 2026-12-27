# Modules: a reusable interface, consumed twice, versioned by path and upgraded on purpose

Author: Animesh Kumar Dubey

> Terraform 1.17.3, hashicorp/local 2.5.3, hashicorp/random 3.7.2 (pinned in the root only).
> Run `make test` from inside this folder.

Builds on [02-variables-outputs-and-for-each](../02-variables-outputs-and-for-each/) (variables and
outputs are a module's interface). Next: [05-environments](../05-environments/) (one module, one
directory per environment) and [06-terraform-test](../06-terraform-test/) (testing a module in isolation).

![The root configuration calls module.name three times (naming/v1), static-site v2 for blog and docs, static-site v1 for wiki; each instance owns its own random_id and files in state](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  R[root main.tf<br/>pins providers] --> N["module.name[blog, docs, wiki]<br/>./modules/naming/v1"]
  N -->|name| B[module.blog<br/>static-site/v2]
  N -->|name| D[module.docs<br/>static-site/v2]
  N -->|name| W[module.wiki<br/>static-site/v1]
  B --> SB[(random_id + 2 pages + index)]
  D --> SD[(random_id + 2 pages + index)]
  W --> SW[(random_id + 2 pages)]
```

## The problem

Copy-paste is how most Terraform estates start: the blog's 40 lines become the docs' 40 lines with
three names changed. Six months later there are nine copies, each with a different fix, and a policy
change ("every bucket must block public access") is nine pull requests. A module turns those 40 lines
into one implementation with an interface: inputs (variables) and outputs.

Modules bring their own failures. A module that pins `version = "2.5.3"` forces every root that uses it
onto that exact version, so two modules with different pins cannot be used together. A module that
configures a `provider` block cannot be used with `for_each` or with another region. And a change to a
shared module is a change to every caller at once, unless callers pin a version. Here the version is
the path (`./modules/static-site/v2`): blog and docs are on v2, wiki stays on v1 until someone upgrades
it, and the test shows exactly what that upgrade costs (2 files replaced, 1 created, the site id kept).

## When to use it and when not to

**Use a module** when the same group of resources appears twice or more, when a team owns a building
block others consume (a bucket with encryption and logging, a service with its alarms), or to give a
naming convention one implementation (`naming/v1` here has no resources at all).

**Do not** wrap a single resource in a module that only renames its arguments; it adds a layer to every
plan and every upgrade for nothing. Do not nest modules more than two deep: plans become unreadable
(`module.a.module.b.module.c.aws_x.y`) and moving anything needs `moved` blocks at every level.

| Versioning | How | Good for | Cost |
|---|---|---|---|
| By path (this lesson) | `source = "./modules/static-site/v2"` | a monorepo, modules owned by the same team | old majors stay in the tree until every caller moves |
| By Git tag | `source = "git::https://...//static-site?ref=v2.1.0"` | modules shared across repositories | a release process; `ref` must be a tag, not a branch |
| By registry | `source = "acme/static-site/local"` + `version = "~> 2.1"` | many consumers, semantic version ranges | a private registry to run |

## Requirements

**Functional (checked by the tests)**

* `module.name` (for_each over blog, docs, wiki) returns `acme-dev-<app>`; every site's name comes from it.
* `static-site/v2` is consumed twice and `v1` once; every instance has its own `random_id`, so the three
  site ids differ; v2 writes an index whose content is the exact list of links in key order.
* Changing `environment` renames everything: 11 replacements (3 `random_id` via `keepers`, 8 files).
* Upgrading wiki to v2 without `terraform init` fails and says to run it; after init the plan touches only
  `module.wiki` (2 replaced, 1 created) and `site_id` survives.

**Non-functional**

* Modules declare floors (`>= 2.5, < 3.0`), never exact pins, and no `provider` or `backend` blocks.
* v2 keeps every v1 output with the same meaning (`site_id`, `page_paths`, `page_count`) and the same
  resource addresses, so the upgrade needs no `moved` blocks.
* Every variable and output, in the root and in the modules, is described; every input is validated.

## How it works

**The module interface.** `modules/static-site/v2/variables.tf` declares typed, validated inputs:

```hcl
variable "pages" {
  type = map(object({ title = string, body = string }))
  validation {
    condition     = !contains(keys(var.pages), "index")
    error_message = "\"index\" is reserved: v2 generates index.html itself."
  }
}
```

**Providers.** The module says what it needs, not which exact version:

```hcl
required_providers {
  local  = { source = "hashicorp/local",  version = ">= 2.5, < 3.0" }
  random = { source = "hashicorp/random", version = ">= 3.6, < 4.0" }
}
```

The root pins `2.5.3` and `3.7.2`; Terraform picks one version that satisfies every constraint in
the tree. Modules inherit the root's provider configuration, which is why they must not define their own.

**Composition.** The root wires one module's output into another's input:

```hcl
module "name" {
  source   = "./modules/naming/v1"
  for_each = toset(["blog", "docs", "wiki"])
  app      = each.key
}
module "blog" {
  source    = "./modules/static-site/v2"
  site_name = module.name["blog"].name
}
```

**Instances and addresses.** Every module instance has its own namespace in state:
`module.blog.local_file.page["about"]` and `module.docs.local_file.page["install"]` never collide, and
`module.blog.random_id.suffix` is a different value from `module.docs.random_id.suffix`.

**The upgrade.** `upgrade_override.tf` (written by the test, shown in `make clean`) changes wiki's
`source` and the shape of its `pages`. A new source is code Terraform has not installed yet:

| Step | Result |
|---|---|
| `terraform plan` | error: the module source changed, run `terraform init` |
| `terraform init` | installs `static-site/v2` for `module.wiki` |
| `terraform plan` | `page["faq"]`, `page["home"]` replaced (titles now in the content), `index` created |
| `site_id` | unchanged: same address, same `keepers` |

## Run it

| Target | What it does |
|---|---|
| `make apply` | init and apply: 3 sites, 11 resources |
| `make tree` | every file written and every state address |
| `make destroy clean` | remove everything (and an upgrade override if you wrote one) |
| `make unit` / `make regression` / `make integration` / `make test` | the test levels |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_tf03_modules.py` | `fmt`, section rules (exact pins in the root, floors in modules); no provider or backend blocks in modules; v2 used twice, v1 once, no `version` on path sources; naming composed into every site; v2 is a superset of v1's outputs and addresses; the changelog records the breaking change |
| regression | `tests/regression/test_tf03_golden.py` | inventory of the root and the three module folders (offline); normalised plan: 11 creates with file names, contents and keepers |
| integration | `tests/integration/test_tf03_modules_apply.py` | names, page counts, three distinct site ids, exact index content, 11 state addresses; `environment=staging` replaces all 11; the v1 -> v2 upgrade needs init, touches only `module.wiki` and keeps its `site_id` |

## Failure modes

| Failure | How the lesson shows it | Fix |
|---|---|---|
| A shared module change hits every caller | callers pin a path (`v1`, `v2`); wiki stays on v1 | version modules (path, tag or registry) and upgrade callers one at a time |
| Exact pins inside modules conflict | section rule: modules declare floors | pin exactly only in the root (or the lock file) |
| Provider blocks inside a module | unit test forbids them | pass providers with `providers = { aws = aws.eu }` from the root |
| A refactor inside a module renames addresses | v2 keeps v1's addresses (unit test) | when an address must change, ship a `moved` block in the module (lesson 08) |
| Forgetting `terraform init` after a source change | the upgrade test's first plan fails | CI always runs `init` before `plan` |

## Real-world notes

* Most organisations converge on a small set of "golden" modules (network, service, bucket, database)
  owned by a platform team, released by Git tag or a private registry, with a changelog like
  `modules/static-site/CHANGELOG.md` and an upgrade guide for every major.
* Keep module interfaces narrow: every input is a promise. Prefer objects with `optional()` attributes
  over twenty flat variables, and outputs that return whole objects when callers need several attributes.
* Test modules on their own (lesson 06, `terraform test`) and with one real caller.
* Renovate and Dependabot can bump module tags and provider versions; with path versioning the upgrade
  is a code change you review like any other.
