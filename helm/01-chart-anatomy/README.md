# Chart anatomy: one chart, lint, goldens, and an install-upgrade-rollback history on kind

Author: Animesh Kumar Dubey

> Helm v4.3.2, kubeconform v0.7.0, kind v0.33.0, the shared `orders:dev` image. From this folder: `make test` (the integration level needs `make cluster` and `make orders-image` at the repo root first).

Next in this section: [02-templates-and-helpers](../02-templates-and-helpers/) builds out the helpers, [03-values-schema](../03-values-schema/) validates values, [06-chart-testing](../06-chart-testing/) tests the chart. Section index: [helm/](../). Related: [stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (why two interchangeable replicas can be rolled one at a time).

![A Helm chart and its release history: Chart.yaml, values.yaml and templates/ go through helm lint and helm template into helm install/upgrade, which creates the Deployment and Service and one release Secret per revision](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). The same flow as text:*

```mermaid
flowchart LR
  C[Chart.yaml] --> L[helm lint --strict]
  V[values.yaml + -f + --set] -->|merge| T[helm template]
  TP[templates/*.yaml + _helpers.tpl] --> T
  T --> I[helm install / upgrade --wait]
  I --> K[Deployment + Service]
  I -->|one per change| S[(Release Secrets v1..v4)]
  S -->|helm rollback 2| I
```

## The problem

`kubectl apply -f` of hand-written manifests has no notion of a *release*. You cannot ask "what was running before the deploy at 14:02?", you cannot undo the last change as one unit, and two environments that differ by three values need two copies of 95 lines of YAML that drift apart. A chart turns the 95 lines into templates plus a 30-line `values.yaml`, and Helm stores every install, upgrade and rollback as a numbered revision (a Secret named `sh.helm.release.v1.<release>.v<N>`), so `helm rollback orders 2` puts back exactly what revision 2 applied. Without `--wait`, `helm upgrade` returns success the moment the API server accepts the objects, even if every new pod crash-loops; in this lesson's broken upgrade the image does not exist, `--wait` gives up after 60 s, and the revision is recorded as failed while `maxUnavailable: 0` keeps both old pods serving.

## When to use it and when not to

**Use a chart when** the same service is deployed to more than one place with different settings, when you want a versioned, rollback-able unit of deployment, or when you ship software for other people to install (a chart is the de facto package format of Kubernetes).

**Do not** reach for a chart for one static manifest in one cluster (plain YAML or Kustomize is less to learn), or to template logic that belongs in the application (a chart that computes business rules in Go templates is hard to test). If GitOps applies your manifests ([cicd/07-gitops-argocd](../../cicd/07-gitops-argocd/)), Helm is often used only as a renderer; the release history then lives in Git, not in Secrets.

## Requirements

**Functional**

- `Chart.yaml` is `apiVersion: v2`, `type: application`, a SemVer `version`, `appVersion: dev` (the default image tag) and a `kubeVersion` floor of 1.30.
- The chart renders a Deployment (probes on `/healthz/ready` and `/healthz/live`, memory limit, no CPU limit, non-root, read-only root filesystem, all capabilities dropped) and a ClusterIP Service on the named port `http`.
- Names fit a DNS label (63 characters) and drop the chart name when the release already contains it (`orders`, not `orders-orders`).
- `NOTES.txt` tells the user how to reach the release and how to roll back.
- Install, upgrade, a failed upgrade and a rollback leave the history `1 superseded, 2 superseded, 3 failed, 4 deployed "Rollback to 2"`.

**Non-functional**

- `helm lint --strict` and kubeconform (Kubernetes 1.34 schemas, strict) pass for the default and the prod values.
- `helm template` output is byte-for-byte stable (two goldens, 95 lines each).
- A failed upgrade never reduces serving capacity: `maxSurge: 1`, `maxUnavailable: 0`.

## How it works

```
chart/orders/
├── Chart.yaml          metadata: name, version, appVersion, kubeVersion
├── values.yaml         the defaults every template reads
├── .helmignore         what `helm package` leaves out
└── templates/
    ├── _helpers.tpl    named templates: fullname, labels, selectorLabels
    ├── deployment.yaml
    ├── service.yaml
    └── NOTES.txt       printed after install and upgrade
values-prod.yaml        3 replicas, 128Mi, an explicit image tag
```

**Chart.yaml.** `version: 0.1.0` is the chart's own version (bump it when a template changes); `appVersion: "dev"` is what the chart deploys by default. The Deployment uses it when `image.tag` is empty:

```yaml
image: "{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}"
```

`kubeVersion: ">=1.30.0-0"` makes Helm refuse clusters older than 1.30 (the `-0` lets pre-release builds such as `1.31.0-gke.1` match). `helm template --kube-version 1.29.0` fails, which a unit test checks.

**Values precedence.** `values.yaml`, then each `-f` file in order, then each `--set`. `test_values_override_order_file_then_set` renders with `-f values-prod.yaml --set replicaCount=5` and gets 5.

**Selectors are immutable.** `orders.selectorLabels` is only `app.kubernetes.io/name` and `app.kubernetes.io/instance`. `app.kubernetes.io/version` goes in `orders.labels` (metadata), never in the selector: a version in the selector would change it on every upgrade and the API server rejects a changed Deployment selector (`field is immutable`). A unit test asserts it.

**fullname.** `contains .Chart.Name .Release.Name` drops the duplicate; `trunc 63 | trimSuffix "-"` keeps it a DNS label. Helm itself caps release names at 53 characters, so `<53 chars>-orders` is 60, and a unit test checks that a 54-character release name is refused.

**`--wait`.** In Helm 4, `--wait` alone means the `watcher` strategy (kstatus: a Deployment is ready when its new ReplicaSet's pods are available). Without the flag the default is `hookOnly`: Helm waits for hooks, not for your pods.

**Rollback.** `helm rollback orders 2` creates revision 4 with revision 2's manifests and values. Revision 3 stays in the history as a record of the failure.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` | the test levels |
| `make golden` | rewrite the goldens after a deliberate change (review the diff) |
| `make lint`, `make template` | `helm lint --strict` (default and prod values), render with the defaults |
| `make install`, `make upgrade`, `make broken`, `make rollback`, `make history` | walk the four revisions by hand in namespace `h01-demo` |
| `make uninstall` | remove the release and the namespace |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_h01_chart.py` | v2 application chart; all files present; `helm lint --strict` and kubeconform pass for both value sets; probes, limits, non-root, read-only root, selector without version; Service selects the pods and targets a named port; fullname rules and the 53-character release limit; `-f` then `--set` precedence; `kubeVersion` refuses 1.29; NOTES text |
| regression | `tests/regression/test_h01_golden.py` | `helm template` for the default and prod values equals `golden/default.yaml` and `golden/prod.yaml` |
| integration | `tests/integration/test_h01_release.py` | on kind: install, upgrade (greeting `bonjour` served), an upgrade to a missing image fails after 60 s while the old pods keep serving, rollback to 2, and `helm history` reads install, upgrade, failed, `Rollback to 2` |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| Upgrade without `--wait` to a broken image | Helm says `deployed`, pods are in `ImagePullBackOff` | always `--wait` (and `--rollback-on-failure` in CD); the integration test shows the failed revision |
| `maxUnavailable: 1` with 2 replicas | one old pod is killed before the new one is ready: half the capacity during a failed upgrade. The Kubernetes default of 25% is rounded down, so it costs nothing at 2 replicas and one pod from 4 replicas on | `maxUnavailable: 0`, `maxSurge: 1` |
| Version label in the selector | `spec.selector: ... field is immutable` on the first upgrade that changes the version | selector labels are name + instance only |
| Release name over 53 characters | `invalid release name` | short release names; fullname truncates to 63 |
| `image.tag: latest` | pods differ by node; rollback does not roll the image back | pin a tag; `appVersion` as the default |
| Hand edits with `kubectl edit` | the next `helm upgrade` that sets the same field to another value fails: `conflict occurred while applying object` (Helm 4 uses server-side apply); the edit stays | change values, not live objects; `--force-conflicts` takes the field back |

## Real-world notes

- Teams keep the chart in the application's repository and bump `version` with every template change; CI publishes it to an OCI registry (`helm push chart.tgz oci://...`), so a release is "chart 1.4.2 with values X".
- `helm history` keeps 10 revisions by default (`--history-max`); each revision is a Secret holding the gzipped manifests, so very large charts hit the 1 MiB Secret limit.
- Many platforms never run `helm install` in production: Argo CD or Flux render the chart and apply it, and Git is the history. The chart anatomy is the same.
- `helm lint` catches structure, not behaviour; [06-chart-testing](../06-chart-testing/) adds unit tests, `helm test` and `ct lint`.
