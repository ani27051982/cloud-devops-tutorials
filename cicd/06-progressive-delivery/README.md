# Progressive delivery: rolling, canary and blue/green updates of one service with Argo Rollouts on kind

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-06-progressive-delivery.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> Kubernetes on kind v0.33.0, Argo Rollouts v1.10.2 (controller `quay.io/argoproj/argo-rollouts:v1.10.2`), kustomize v5.8.3, kubeconform v0.7.0, image `orders:dev`. From this folder: `make test`; `make install-rollouts canary update status promote` walks through a canary by hand.

Builds on [05-build-scan-push](../05-build-scan-push/) (the image that gets released) and on the Kubernetes section's Deployment lessons. Next: [07-gitops-argocd](../07-gitops-argocd/). Section index: [cicd/](../). Related: [load balancing](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/load-balancing) (a basic canary is a Service balancing across old and new pods) and [graceful degradation](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/graceful-degradation).

![The same pod template under three strategies: a rolling Deployment replaces one pod at a time; a canary Rollout runs 1 new and 4 old pods, waits for a promote, then 3 new and 2 old for 15 seconds, then all new; a blue/green Rollout starts 3 green pods behind the preview Service and switches the active Service on promote; Argo Rollouts v1.10.2 drives both Rollouts](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  subgraph canary [Rollout: canary, 5 replicas]
    A[setWeight 20<br/>1 new, 4 old] --> B{pause<br/>until promote}
    B -->|promote.sh| C[setWeight 60<br/>3 new, 2 old]
    C --> D[pause 15s] --> E[5 new pods<br/>stableRS = new]
  end
  subgraph bluegreen [Rollout: blueGreen, 3 replicas]
    G[green pods<br/>behind orders-preview] --> H{promote}
    H --> I[orders-active selects green<br/>blue kept 30s]
  end
```

Manifests: [manifests/rolling](manifests/rolling/orders.yaml), [manifests/canary](manifests/canary/orders.yaml), [manifests/bluegreen](manifests/bluegreen/orders.yaml); controller install: [argo-rollouts/kustomization.yaml](argo-rollouts/kustomization.yaml).

## The problem

A rolling update replaces every pod as soon as each new one passes its readiness probe. Readiness says the process is up, not that the release is good: a new version that returns wrong prices passes `/healthz/ready` and reaches 100% of users within a minute. Rolling back is another rolling update, another minute of 50/50 traffic.

A canary limits the blast radius: with 5 replicas and `setWeight: 20`, one pod in five, about 20% of requests, runs the new version until someone (or an analysis) says go. Blue/green trades capacity for speed: the whole new version runs beside the old one, is tested through a preview Service, and goes live by changing one selector; going back is the same selector change, as long as the old pods are still there.

## When to use it and when not to

**Rolling** for most internal services: cheapest, no extra controller. **Canary** for user-facing services with real traffic to learn from, ideally with metrics analysis (Argo Rollouts `AnalysisTemplate`) instead of a person. **Blue/green** when two versions must not serve at the same time (a protocol change, a cache format) or when you need an instant switch back.

**Do not** use a basic canary (no traffic router) when you need small percentages: with 5 replicas the smallest step is 20%; 1% needs an Ingress, a Gateway API route or a service mesh doing weighted routing. Do not use blue/green when you cannot afford twice the pods during a release. None of these helps when the database migration in the release is not backward compatible.

## Requirements

**Functional**

- Rolling: 5 replicas, `maxSurge: 1`, `maxUnavailable: 0`; `kubectl rollout undo` brings the previous template back.
- Canary: on an update, the Rollout pauses at step 1 with exactly 1 ready new pod and 4 ready old pods and `stableRS` unchanged; after `promote.sh` it goes to 3/2, waits 15 s by itself, and ends `Healthy` with 5 new pods, `stableRS` = the new hash, step index 4.
- Blue/green: the new version's 3 pods are behind `orders-preview` while `orders-active` still selects the old hash; after `promote.sh`, `orders-active` selects the new hash and the Rollout is `Healthy`.

**Non-functional**

- The three manifests share one pod template (checked), so only the strategy differs.
- The Argo Rollouts install is the upstream manifest at tag v1.10.2 with the controller image pinned to v1.10.2; it is applied with server-side apply.
- Every weight is a whole number of pods; manifests pass kubeconform with the Rollout CRD schema.

## How it works

**Canary steps** (`manifests/canary/orders.yaml`):

```yaml
strategy:
  canary:
    maxSurge: 1
    maxUnavailable: 0
    steps:
      - setWeight: 20
      - pause: {}                 # no duration: waits for a promote
      - setWeight: 60
      - pause:
          duration: 15s
```

Without a traffic router, Argo Rollouts turns a weight into the closest pod counts behind the one Service: 20% of 5 is 1 new and 4 old pods. A weight that is not a whole number of pods is approximated, and with `maxSurge` the controller may keep one extra pod if that comes closer: `setWeight: 25` still gives 1 new and 4 old, `setWeight: 10` gives 1 new and 5 old (17%). `scripts/canary_plan.py` uses the same rule and prints this for every step. The first version of a Rollout skips the steps.

**Blue/green** sets `activeService` and `previewService`; the controller adds `rollouts-pod-template-hash` to each Service's selector, so each points at exactly one ReplicaSet. `autoPromotionEnabled: false` makes it wait; `scaleDownDelaySeconds: 30` keeps the old pods for a quick switch back.

**Promote without the plugin** (`scripts/promote.sh`). `kubectl argo rollouts promote` sends two patches, and the script sends the same ones: when the Rollout has pause conditions, clear them through the status subresource (the controller then completes the pause step itself); otherwise, for a canary, move `status.currentStepIndex` on by one. A person's `spec.paused: true` is set back to false.

```sh
kubectl -n "$ns" patch rollout "$name" --subresource=status --type=merge -p '{"status":{"pauseConditions":null}}'
```

**Pinned install.** The manifest at a tag in the Argo Rollouts repository names the image `:latest` (the release assets name the version); the kustomization fixes that with `images: newTag: v1.10.2`, and a unit test renders it and checks.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `integration` / `golden` | the test levels |
| `make plan` | the canary plan as JSON |
| `make install-rollouts` | Argo Rollouts on the current cluster |
| `make canary`, `make update`, `make status`, `make promote`, `make clean` | a canary in namespace `c06-demo`, step by step |

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c06_strategies.py` | kubeconform with the Rollout CRD schema (7 objects); the rendered install pins `quay.io/argoproj/argo-rollouts:v1.10.2`, includes the CRDs and puts namespaced objects in `argo-rollouts`; one pod template for all three; rolling never drops below 5; canary weights rise, are whole pods, and have one manual and one timed pause; blue/green services and no auto-promotion; pause durations; shellcheck on `promote.sh` |
| regression | `tests/regression/test_c06_plan_golden.py` | the canary plan equals `golden/canary-plan.json`; peak pods, human gate and rollback per strategy equal `golden/strategies.json` |
| integration | `tests/integration/test_c06_rollouts.py` | on kind with Argo Rollouts: rolling update then undo; canary paused at step 1 with 1 new and 4 old ready pods, promoted, Healthy with 5 new; blue/green preview on green and active on blue until the promote, then active on green |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| `setWeight: 10` with 5 replicas | 1 new and 5 old pods: the canary gets 17% of the traffic, not 10% | weights that are whole pods, or a traffic router |
| Canary with no pause or analysis | it reaches 100% in a minute, like a rolling update | an indefinite pause or an `AnalysisTemplate` before the big step |
| Blue/green with `scaleDownDelaySeconds: 0` | switching back means starting the old pods again | keep the old ReplicaSet for a few minutes |
| A large CRD applied client-side (Argo CD's ApplicationSet in the next lesson is one) | `metadata.annotations: Too long`: the last-applied copy is over 256 KiB | `kubectl apply --server-side` |
| Controller image `:latest` | an upgrade of the controller with no commit | pin the image (`images:` in the kustomization) |
| Promote with a plain `kubectl patch` (no `--subresource=status`) | the patch is accepted but status does not change | patch the status subresource (kubectl 1.24 or later) |
| Readiness probe too lax | a bad version passes every step | probe something that exercises the release, plus analysis |

## Real-world notes

- Production canaries usually run with a traffic router (NGINX Ingress, Istio, Gateway API) and an `AnalysisTemplate` that queries Prometheus for error rate and latency; the pause becomes "wait 10 minutes and check", and a person only looks at failures.
- Blue/green is common for stateful edge services and for anything with long-lived connections, where the preview Service lets a smoke test run against the full new version before users see it.
- Teams often use Argo Rollouts together with Argo CD (the next lesson): Git says which version, the Rollout says how fast it goes out.
