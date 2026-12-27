# Dependencies and library charts: one library, two app charts, an umbrella with conditions and tags

Author: Animesh Kumar Dubey

> Helm v4.3.2, kubeconform v0.7.0, kind v0.33.0, the shared `orders:dev` image. From this folder: `make test`; `make deps` builds the dependencies in place.

Builds on [02-templates-and-helpers](../02-templates-and-helpers/) (the helpers move into a library here). Next: [06-chart-testing](../06-chart-testing/). Section index: [helm/](../). Related: [microservices vs modular monolith](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/microservices-vs-modular-monolith) (when one umbrella release for several services is a good idea).

![The common library chart is a file:// dependency of orders-api and orders-worker, which are file:// dependencies of the platform umbrella; installing platform as release shop applies conditions and tags](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  C[common<br/>type: library] -->|file://../common| A[orders-api]
  C -->|file://../common| W[orders-worker]
  A -->|file://../orders-api<br/>condition orders-api.enabled<br/>tags backend, http| P[platform umbrella]
  W -->|file://../orders-worker<br/>condition orders-worker.enabled<br/>tags backend, async| P
  P -->|helm install shop| R[(release shop)]
```

## The problem

Ten services, ten charts, ten copies of the same 60-line Deployment. A security fix (drop all capabilities, add a seccomp profile) becomes ten pull requests, and the one that is forgotten is the one that gets exploited. Labels drift too: one chart says `app: orders`, another `app.kubernetes.io/name: orders`, and the dashboards and cost reports that select on labels silently miss services.

A **library chart** holds the templates once; application charts `include` them. Every Deployment in this lesson is the same 54 lines of `common.deployment`, and a unit test checks that the API and the worker have exactly the same label keys, container fields, security context and probe shape. An **umbrella chart** then installs several charts as one release, with **conditions** and **tags** to switch them per environment.

## When to use it and when not to

**Use a library chart** when three or more charts share templates and you can version the library (a change to it is a change to every caller, so it needs its own tests and release notes).

**Use an umbrella** for things that are released together (a product made of an API and its worker, a dev environment with all its parts). **Do not** use one umbrella for independent services with different release cadences: one failed subchart fails the whole release, `--rollback-on-failure` then rolls back all of them, and every upgrade touches everything.

**file://** dependencies suit a monorepo (this one). Across repositories, publish charts to an OCI registry and depend on `oci://registry/charts` with a version range.

## Requirements

**Functional**

- `common` is `type: library`, contains only `_`-prefixed template files, and cannot be installed (`library charts are not installable`).
- `orders-api` (Deployment + Service, 2 replicas) and `orders-worker` (Deployment, 1 replica) are built only from `common` templates.
- `platform` depends on both by `file://`, with a condition and tags each, and passes values (`orders-api.replicaCount`) and globals (`global.environment`) down.
- Switches: default installs both; `tags.backend=false` installs nothing; `tags.async=false` keeps the worker (its `backend` tag is still true); `orders-worker.enabled=false` drops the worker; `orders-api.enabled=true` with `tags.backend=false` installs the API (a set condition beats tags).

**Non-functional**

- Dependencies are built leaves first; building the umbrella first is shown to fail.
- Builds happen in a temporary copy in the tests, so the repository never contains generated `.tgz` files (`.gitignore` covers `make deps`).
- `helm lint --strict` and kubeconform pass; three renders are goldens.

## How it works

The library's Deployment is a named template that reads the **caller's** values (`charts/common/templates/_deployment.tpl`):

```gotemplate
{{- define "common.deployment" -}}
...
  replicas: {{ .Values.replicaCount }}
...
        - name: {{ .Chart.Name }}
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
```

and each app chart's template is one line: `{{ include "common.deployment" . }}`. The dot is the app chart's context, so `.Chart.Name` is `orders-api` or `orders-worker`. The keys every caller must provide (`component`, `replicaCount`, `image`, `env`, `resources`) are the library's contract; `component` is `required`.

**Dependencies** (`charts/platform/Chart.yaml`):

```yaml
dependencies:
  - name: orders-worker
    version: 0.1.0
    repository: file://../orders-worker
    condition: orders-worker.enabled
    tags: [backend, async]
```

`helm dependency build charts/platform` packages `../orders-worker` **as it is on disk** into `charts/platform/charts/orders-worker-0.1.0.tgz`. If `orders-worker` has not had its own `common` dependency built, the archive lacks it and the render fails with `no template "common.deployment"`; `test_building_the_umbrella_before_its_leaves_fails` shows this. `Chart.lock` records versions and a digest (and a `generated` timestamp, which is why it is not a golden).

**Conditions and tags.** A chart is enabled when its condition path resolves to true; if the path is **not set** anywhere, the tags decide (enabled if any of its tags is true). That is why neither the umbrella nor the subcharts set `enabled` in their `values.yaml`: a default `enabled: true` would make `--set tags.backend=false` do nothing. Disabled subcharts are removed from `.Chart.Dependencies`, which the umbrella's `NOTES.txt` lists.

**Globals.** `global.environment` is visible to every chart as `.Values.global.environment`; `common.labels` adds it as a label with `(.Values.global).environment`, which is safe when a chart is rendered alone without globals.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make deps` | `helm dependency build` for orders-api, orders-worker, platform (in that order) |
| `make render` | the umbrella with default switches |
| `make install`, `make worker-off`, `make uninstall` | release `shop` in `h05-demo`; switch the worker off with a condition |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_h05_dependencies.py` | library type, `_` files only, not installable; `file://` and matching versions; conditions and tags declared, no `enabled` defaults; umbrella-first build fails; build makes 2 archives and a lock, `dependency list` says ok; lint and kubeconform; 5 switch combinations; umbrella values and globals reach subcharts; numbers in `env` keep their digits; API and worker share one shape |
| regression | `tests/regression/test_h05_golden.py` | `default.yaml`, `worker-off.yaml`, `backend-off-api-on.yaml` |
| integration | `tests/integration/test_h05_umbrella.py` | on kind: both Deployments ready, NOTES lists both, the API serves its greeting; `orders-worker.enabled=false` deletes the worker |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Umbrella built before its leaves | `no template "common.deployment"` | build leaves first (`make deps`), or publish subcharts to a registry |
| `enabled: true` default in values | tags have no effect | leave condition paths unset, or document that conditions are the only switch |
| Library change breaks a caller | every caller fails to render | goldens per caller (this lesson), bump the library version and caller ranges deliberately |
| Stale `charts/*.tgz` committed | a subchart change is ignored until someone rebuilds | do not commit archives with `file://`; CI builds them |
| Value under the wrong key | `replicaCount: 4` at the umbrella's top level does nothing | subchart values live under the subchart's name |
| One subchart fails in an umbrella | the release is marked failed while the other subcharts already run the new version; with `--rollback-on-failure` all of them go back | separate releases for independently released services |

## Real-world notes

- Bitnami's `common` library is the best-known example; platform teams publish their own (`acme-common`) so every service gets the same labels, probes and security context, and change it through a versioned release.
- Umbrellas are common for local and preview environments (one `helm install` for the whole product) and less common in production, where services deploy independently.
- With OCI registries (`helm push`, `oci://` dependencies) the build order problem goes away: each chart is published with its own dependencies inside.
