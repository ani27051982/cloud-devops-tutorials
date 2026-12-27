# Values schema: values.schema.json that rejects typos, wrong types and unsafe prod settings before anything renders

Author: Animesh Kumar Dubey

> Helm v4.3.2 (JSON Schema draft 2020-12), kubeconform v0.7.0, kind v0.33.0. From this folder: `make test`.

Builds on [01-chart-anatomy](../01-chart-anatomy/) (the same chart, plus `environment` and a schema) and [02-templates-and-helpers](../02-templates-and-helpers/) (`required` is the template-time version of one schema rule). Next: [06-chart-testing](../06-chart-testing/). Section index: [helm/](../).

![values.yaml and -f/--set are merged, validated by values.schema.json, and only valid values are rendered; invalid ones exit 1 with a JSON pointer to the bad key and nothing reaches the cluster](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  D[values.yaml] --> M[merge: defaults, -f, --set]
  F[-f cases/*.yaml, --set] --> M
  M --> S{values.schema.json}
  S -->|valid| R[render templates] --> K[manifests / release]
  S -->|invalid| E[exit 1: at '/replicaCount': minimum: got 0, want 1<br/>no revision, no objects]
```

## The problem

Helm values are untyped YAML. Without a schema, `replicas: 3` (the chart reads `replicaCount`) is silently ignored and you ship 2 pods; `replicaCount: three` renders `replicas: three` and the API server rejects the Deployment only at install time; `memory: 64M` is 64,000,000 bytes, not 64 MiB, and the pod is OOM-killed 5% earlier than you planned; `tag: latest` installs fine and makes rollbacks meaningless. Each of these is found minutes later in a cluster, or never. A schema finds all nine cases in this lesson in under a second, at `helm lint` time, with a JSON pointer to the bad key.

## When to use it and when not to

**Use a schema** for every chart that someone other than its author installs, and for every chart whose values come from many files (per-environment overrides, umbrella charts). Close objects with `additionalProperties: false` so typos are errors.

**Be careful** with closed objects in charts that are meant to be extended by free-form maps (`podAnnotations`, `extraEnv`): leave those maps open (`"additionalProperties": {"type": "string"}`). A schema also does not replace template checks for things it cannot express, such as "this Secret must exist in the cluster" (use `lookup` and `fail`, or a pre-install hook).

## Requirements

**Functional**

- Every key of `values.yaml` is described in the schema, and every `.Values.x` a template reads exists in it (two unit tests walk both).
- Rejected, with the message in the case file's `# expect:` line: an unknown key, `replicaCount` of 0 or as a string, `image.tag: latest`, memory without `Mi`/`Gi`, a port over 65,535, an unknown environment, an upper-case repository, and `environment: prod` with fewer than 3 replicas or no tag.
- Accepted: dev, prod (3 replicas, explicit tag) and staging with percentage rollout settings.
- `--set` values are validated exactly like files.

**Non-functional**

- Validation happens before rendering: on failure `helm template` prints nothing to stdout, `helm install` creates no release and no objects, `helm upgrade` adds no revision.
- The error lines are stable (one golden file), so tooling that greps them keeps working across upgrades.

## How it works

Helm validates the **merged** values (defaults, `-f` files, `--set`) against `values.schema.json` in `helm lint`, `template`, `install` and `upgrade`. Helm 4 understands draft 2020-12, including `$defs`, `$ref`, `if`/`then` and `oneOf`.

Closed objects turn typos into errors:

```json
"type": "object",
"additionalProperties": false,
"required": ["environment", "replicaCount", "image", "greeting", "service", "resources", "strategy"]
```

Reusable definitions:

```json
"memory": {"type": "string", "pattern": "^[0-9]+(Mi|Gi)$"},
"intOrPercent": {"oneOf": [{"type": "integer", "minimum": 0}, {"type": "string", "pattern": "^[0-9]{1,3}%$"}]}
```

A conditional rule for production, which no single-field check can express:

```json
"allOf": [{
  "if": {"properties": {"environment": {"const": "prod"}}},
  "then": {"properties": {"replicaCount": {"minimum": 3},
                          "image": {"required": ["tag"], "properties": {"tag": {"minLength": 1}}}}}
}]
```

`image.tag` uses `"not": {"const": "latest"}`. Go's regular expressions have no negative lookahead, so `not` is the way to forbid one value; the price is a terse message (`'not' failed`).

What the user sees for `cases/bad/prod-rules.yaml` (`environment: prod` and nothing else):

```
Error: values don't meet the specifications of the schema(s) in the following chart(s):
orders:
- at '': 'allOf' failed
  - at '': validation failed
    - at '/image/tag': minLength: got 0, want 1
    - at '/replicaCount': minimum: got 2, want 3
```

The two nested lines come out in either order from run to run (the validator walks a Go map); the regression test sorts each run of equally indented lines before comparing.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make good` | `helm lint --strict` with every `cases/good/*.yaml` |
| `make bad` | `helm template` with every `cases/bad/*.yaml`, failing if any of them renders |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_h03_schema.py` | draft 2020-12, closed at the top; values.yaml and templates agree with the schema; 3 good files lint and pass kubeconform; each of the 9 bad files fails both lint and template with its expected message and renders nothing; `--set` is validated; the prod rule applies only in prod; a closed parent refuses its subchart's section and a closed subchart refuses `global` |
| regression | `tests/regression/test_h03_errors.py` | the error lines for all 9 bad cases equal `golden/schema-errors.json` |
| integration | `tests/integration/test_h03_install.py` | on kind: a bad install leaves no release, Deployment, Service or release Secret; a bad upgrade leaves the history at revision 1 `deployed` |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| No `additionalProperties: false` | typo keys ignored, defaults used silently | close every object you own |
| Closing a free-form map | users cannot add annotations | `"additionalProperties": {"type": "string"}` for maps |
| Schema and templates drift | a new value works but is unvalidated, or a schema key nobody reads | the two walking unit tests |
| Closed schemas and subcharts | the parent's schema is checked against all values, subchart sections included, and Helm adds `global` to every subchart's values: `additional properties 'orders' not allowed`, `additional properties 'global' not allowed` | name each subchart as a property in the parent's schema, allow `global` in a chart that is used as a subchart (this one would need it); each subchart still validates its own section |
| Terse messages (`'not' failed`) | users do not know what to change | add `description`, or a template `fail` with a sentence for the most common mistakes |
| Grepping error text in CI | breaks when Helm or the validator changes wording | the golden file catches it on upgrade |

## Real-world notes

- Big public charts generate the schema from annotated `values.yaml` (helm-values-schema-json, helm-schema), so the schema and the defaults never drift.
- Editors pick up `values.schema.json` through the YAML language server (`# yaml-language-server: $schema=...`), so users see the errors while typing.
- Platform teams add organisation rules here (`environment` enum, prod minimums) instead of in admission webhooks: the error appears in the pull request, not at deploy time. Admission policies (Kyverno, Gatekeeper) still back them up for anything not deployed by this chart.
