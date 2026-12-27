# Templates and helpers: named templates, range/with, required, tpl, and a checksum that rolls pods on config change

Author: Animesh Kumar Dubey

> Helm v4.3.2, kubeconform v0.7.0, kind v0.33.0, the shared `orders:dev` image. From this folder: `make test` (integration needs the kind cluster and `orders:dev` loaded, see the root `Makefile`).

Builds on [01-chart-anatomy](../01-chart-anatomy/). Next: [03-values-schema](../03-values-schema/) rejects bad values before any template runs; [05-dependencies-and-library-charts](../05-dependencies-and-library-charts/) moves these helpers into a library chart. Section index: [helm/](../).

![Values flow through the named templates in _helpers.tpl into a ConfigMap, a Deployment whose checksum/config annotation is the sha256 of the rendered ConfigMap, and an optional Ingress](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  V[values.yaml + examples/values-*.yaml] --> H[_helpers.tpl<br/>orders.fullname, labels,<br/>orders.image, orders.env]
  V -->|tpl| CM[ConfigMap]
  CM -->|sha256sum| A[checksum/config annotation]
  H --> D[Deployment]
  A --> D
  H --> I[Ingress, range hosts and paths]
  D -->|config changed| R[new ReplicaSet: every pod replaced]
  D -->|only replicas changed| S[same ReplicaSet: pods kept]
```

## The problem

Kubernetes restarts pods when the **pod template** changes, not when a ConfigMap they read changes. Edit the greeting in a ConfigMap and nothing happens: pods that read it as an environment variable keep the old value until something else restarts them, possibly days later, possibly only some of them (two versions of the config in production at once). The fix is to put a hash of the config into the pod template, so a config change is a template change. Done by hand it is forgotten; done in a helper it is automatic.

The second problem is copy-paste. The first chart's labels block appears in every object; a chart with eight objects has eight copies, and the one you forget to update makes a Service select nothing. Named templates (`define` / `include`) keep one copy. In this chart the label block is written once and used by four objects.

## When to use it and when not to

**Use** named templates for anything repeated twice or more (names, labels, image reference), `required` for values with no sane default, `tpl` when users must reference release data inside a value (`"hello from {{ .Release.Name }}"`), and the checksum annotation for every ConfigMap or Secret the pods read at startup.

**Do not** use `tpl` on values you do not control: it executes any template the value contains, including `lookup` against the cluster. Do not hash a Secret into an annotation if the annotation is visible to people who must not learn when the secret changed (rare, but the hash changes with it). Skip the checksum when the application reloads its config file itself (mounted ConfigMap volumes update in about a minute); a rollout would then be a needless restart.

## Requirements

**Functional**

- `image.repository` is required: an empty value fails the render with `image.repository is required (for example: orders)`.
- `image.registry` is optional and a trailing `/` is tolerated (`ghcr.io/acme/` and `ghcr.io/acme` give the same image).
- `config.greeting` goes through `tpl`; the default renders `hello from <release>`.
- `extraEnv` (a map) renders sorted by name, with every value quoted as a string.
- `nodeSelector` and `tolerations` are left out when empty (`with`).
- The Ingress has one rule per host and one path per entry; the backend name comes from the root scope (`$`).
- `checksum/config` changes when `config.*` changes and does not change for `replicaCount` or `service.port`.

**Non-functional**

- `helm lint --strict` and kubeconform pass for the default, dev and prod values; three goldens are stable.
- On kind: scaling 2 to 3 keeps the 2 existing pods; a greeting change replaces all 3 and the new greeting is served.

## How it works

`include` versus `template`: `template` writes its output directly, so it cannot be piped. `include` returns a string, so `{{- include "orders.labels" . | nindent 4 }}` indents it correctly wherever it is used. All helpers here are used through `include`.

**required** (`_helpers.tpl`):

```gotemplate
{{- $repo := required "image.repository is required (for example: orders)" .Values.image.repository -}}
```

The render stops with that message. It is the template-time cousin of the JSON schema in [03-values-schema](../03-values-schema/), and only checks presence.

**range over a map** is ordered by key (Go templates sort map keys), so `extraEnv: {SHUTDOWN_GRACE_SECONDS: 20, DRAIN_DELAY_SECONDS: 5}` always renders `DRAIN_DELAY_SECONDS` first and the golden stays stable. `quote` turns `20` into `"20"`; an unquoted number in `env[].value` is rejected by the API server.

**Numbers need care.** Helm reads every number in a values file as a float64, so `quote` or `toString` alone prints `12345678` as `1.2345678e+07` and `1000000` as `1e+06` (`--set` parses integers and does not show it). The service would then fail to parse its own setting. `orders.string` passes strings through and prints everything else with `toJson`, which keeps the digits:

```gotemplate
value: {{ include "orders.string" $value | quote }}
```

**with** changes the scope (`.`) to the value and skips the block when it is empty:

```gotemplate
{{- with .Values.nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 8 }}
{{- end }}
```

Inside `with` or `range`, `.` is no longer the root, so the Ingress uses `include "orders.fullname" $`: `$` is always the root context.

**tpl** renders a string as a template with the given context: `{{ tpl .Values.config.greeting . }}`. The dev values use `"dev build of {{ .Chart.Name }} {{ .Chart.Version }}"`, which renders `dev build of orders 0.2.0`.

**The checksum** (`templates/deployment.yaml`):

```yaml
annotations:
  checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }}
```

It renders the ConfigMap template again and hashes the text: 64 hex characters in the pod template. Same config, same hash, same ReplicaSet; different config, a new ReplicaSet and a normal rolling update (`maxSurge: 1`, `maxUnavailable: 0`).

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | test levels; rewrite goldens |
| `make render-dev`, `make render-prod` | render with `examples/values-dev.yaml` or `values-prod.yaml` |
| `make install`, `make scale`, `make reconfigure`, `make pods` | by hand: scale keeps the pods (same `pod-template-hash`), reconfigure replaces them |
| `make uninstall` | remove the release and namespace `h02-demo` |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_h02_templates.py` | lint and kubeconform for default, dev and prod; `required` message; registry with and without `/`; `tpl` with release and chart data; map range sorted and quoted; `12345678` from a values file keeps its digits; `with` drops empty blocks; nested range with `$`; checksum changes only with config; GREETING comes from the ConfigMap |
| regression | `tests/regression/test_h02_golden.py` | `golden/default.yaml`, `dev.yaml`, `prod.yaml` (161 non-empty lines for prod) |
| integration | `tests/integration/test_h02_rollout.py` | on kind: 2 to 3 replicas keeps the original pods; a greeting change replaces all 3 and `/version` serves it |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| No checksum annotation | ConfigMap updated, pods keep the old value until they happen to restart | `checksum/config` on the pod template (this lesson) |
| Checksum over the whole rendered file | the ConfigMap's labels include the chart version, so a chart bump rolls the pods even when the data did not change | accept it (a chart bump is a deploy), or hash only the data: `{{ .Values.config \| toJson \| sha256sum }}` |
| `template` instead of `include` | wrong indentation, `nindent` cannot be applied, YAML parse error | always `include` |
| `.` inside `range` | `can't evaluate field Chart in type string` (over strings), `nil pointer evaluating interface {}.Name` for `.Release.Name` (over maps) | use `$` for the root |
| Unquoted numbers in env | `.env[name="A"].value: expected string, got ...` from the server-side apply Helm 4 uses | `quote` |
| `toString \| quote` on a large number | the pod gets `1e+06` instead of `1000000`, with no error from Helm or Kubernetes | `orders.string` (this lesson), or write the number as a string in the values |
| `tpl` on user-supplied text | arbitrary template execution, including `lookup` | only `tpl` values the chart owner writes |
| Missing required value | a Deployment with image `:dev` that never pulls | `required` (render time) or a schema (03) |

## Real-world notes

- The checksum pattern is in many public charts (Bitnami, for example); tools such as Reloader or Kustomize's `configMapGenerator` hash suffix solve the same problem outside Helm.
- Large organisations keep their helpers in a library chart ([05](../05-dependencies-and-library-charts/)) so every team's chart gets the same labels, which is what cost allocation and alerting select on.
- `helm template` with goldens per values file is cheap insurance: a helper change that alters 40 charts shows up as a diff in review, not as an incident.
