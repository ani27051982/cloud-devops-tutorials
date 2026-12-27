# Deployments and Services: labels, selectors, scaling and rollout history on kind

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (manifests validated against the 1.34.0 schemas), kustomize v5.8.3, kubeconform, the shared `orders:dev` image. Run `make test` from inside this folder (the integration level needs `make cluster orders-image` from the repository root first).

First lesson of the [kubernetes](../) section; every later lesson builds on the Deployment and Service written here. Related in engineering-tutorials: [stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (why a pod must be safe to add and remove) and [load-balancing](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/load-balancing) (what a Service does with its endpoints).

![A Deployment owns ReplicaSets which create pods; a ClusterIP Service selects the pods by label, lists them in an EndpointSlice and sends traffic to the ready ones](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)). The Mermaid diagram shows the same flow.*

```mermaid
flowchart LR
  C[kubectl port-forward<br/>svc/orders 8080:80] -->|GET /version| S[Service orders<br/>ClusterIP :80]
  S --> E[EndpointSlice<br/>pods and their ready condition]
  E -->|ready pods with name=orders,<br/>component=api| P[orders pods<br/>:8080]
  D[Deployment orders<br/>replicas 2] -->|owns| R1[ReplicaSet 1.0.0]
  D -->|owns| R2[ReplicaSet 1.1.0]
  R1 -->|creates| P
  R2 -->|creates| P
```

## The problem

A container started by hand (`docker run`, or a bare Pod) has nobody watching it. When its node is drained, its process OOMs or its image changes, it is gone, and every client that had its IP address fails. With 2 replicas behind fixed IPs, one pod restart costs 50% of requests until a human notices. Kubernetes splits the job in two: a **Deployment** keeps N copies of a pod template running and replaces them one by one when the template changes, and a **Service** gives clients one stable name (`orders.<namespace>.svc`) and virtual IP that always points at the pods that are ready right now. The two never refer to each other by name. They meet through **labels**, and that is where most first deployments go wrong: a selector that includes the version label (so release 1.1.0 needs a new Deployment, because selectors are immutable), a Service selector that matches nothing (zero endpoints, every request refused), or a `kubectl scale` that the next `kubectl apply` silently undoes.

## When to use it and when not to

**Use a Deployment and a ClusterIP Service when**

- the pods are interchangeable: any replica can serve any request (stateless HTTP and gRPC services, workers);
- you want rolling updates with history (`kubectl rollout history`, `undo`) and self-healing;
- other workloads in the cluster call the service by name.

**Use something else when**

- each replica needs its own identity or disk: a StatefulSet ([07](../07-statefulset-postgres/));
- the work runs to completion: a Job or CronJob ([08](../08-jobs-and-cronjobs/));
- one pod per node (log shippers, CNI agents): a DaemonSet;
- clients outside the cluster need it: an Ingress or Gateway in front of the ClusterIP Service ([09](../09-ingress-and-gateway-api/)), not `type: NodePort` on every service.

## Requirements

**Functional (checked by the tests)**

- 2 replicas of `orders:dev` (`imagePullPolicy: IfNotPresent`, loaded into kind), readiness on `/healthz/ready`.
- A ClusterIP Service on port 80 that targets the container port by name (`http`).
- The selector holds only labels that never change (`app.kubernetes.io/name`, `app.kubernetes.io/component`).
- `POST /orders` through the Service returns `201`; scaling to 3 gives 3 ready endpoints.
- A release (1.0.0 to 1.1.0) shows up in `kubectl rollout history` with its change cause; `kubectl rollout undo` brings 1.0.0 back as revision 3 by reusing the old ReplicaSet.

**Non-functional**

- Rolling update with `maxSurge: 1`, `maxUnavailable: 0`: capacity never drops below 2 during a release.
- 5 old ReplicaSets kept for rollback (`revisionHistoryLimit: 5`), not the default 10.
- Pods run as non-root with a read-only root filesystem, no capabilities and no service account token.
- Every manifest passes `kubeconform -strict` for Kubernetes 1.34.0.

## How it works

| File | What it is |
|---|---|
| [`k8s/kustomization.yaml`](k8s/kustomization.yaml) | the two resources; no namespace (the caller picks it) and no `commonLabels` |
| [`k8s/deployment.yaml`](k8s/deployment.yaml) | the Deployment |
| [`k8s/service.yaml`](k8s/service.yaml) | the ClusterIP Service |

The selector is the Deployment's identity:

```yaml
  selector:
    matchLabels:
      app.kubernetes.io/name: orders
      app.kubernetes.io/component: api
  template:
    metadata:
      labels:
        app.kubernetes.io/name: orders
        app.kubernetes.io/component: api
        app.kubernetes.io/version: "1.0.0"   # informational: not part of the selector
```

`spec.selector` is immutable after creation; the API server rejects a change with `field is immutable`. Put the version in it and every release needs a delete and re-create (a full outage) instead of a rolling update. The template may carry more labels than the selector; it must carry all of the selector's labels or the API server rejects the Deployment. kustomize's `commonLabels` adds labels to selectors too, which is why this lesson does not use it (the newer `labels:` field with `includeSelectors: false` is the safe form).

The Service finds pods the same way, and targets a port by name:

```yaml
  selector:
    app.kubernetes.io/name: orders
    app.kubernetes.io/component: api
  ports:
    - name: http
      port: 80
      targetPort: http
```

The EndpointSlice controller writes every pod that matches the selector into an EndpointSlice, with a `ready` condition; kube-proxy on every node turns the **ready** ones into iptables or nftables rules for the virtual IP. A pod that fails readiness stays running and stays in the slice as `ready: false`, but gets no traffic. `targetPort: http` means the container can move from 8080 to 9090 without touching the Service.

The rollout settings:

```yaml
  revisionHistoryLimit: 5
  strategy:
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
```

A template change creates a new ReplicaSet. With 2 replicas, `maxSurge: 1` and `maxUnavailable: 0` the controller goes 2+0, 2+1, 1+1, 1+2, 0+2: at most 3 pods, never fewer than 2 ready. The annotation `kubernetes.io/change-cause` on the Deployment is copied into the new ReplicaSet and is what `rollout history` prints; set it in the manifest with each release (the old `--record` flag is gone).

What the integration test does, in order: apply, wait for 2 ready endpoints, create an order through `kubectl port-forward svc/orders` (port-forward picks one pod behind the Service and tunnels to it, around the virtual IP; the store is in memory per pod, so a second request through the Service could land on a pod that has never seen the order, which is what [07](../07-statefulset-postgres/) fixes), `kubectl scale --replicas=3` and wait for 3 endpoints, apply the manifest with 1.1.0 (replicas goes back to 2), check history, `kubectl rollout undo`, check that `/version` says 1.0.0 again, that there are still exactly 2 ReplicaSets, and that the revision is 3.

## Run it

```bash
make cluster orders-image   # from the repository root: kind cluster "cdt" and the image
make deploy                 # namespace orders-01, apply, wait for the rollout
make port-forward           # then: curl localhost:8080/version
make history                # kubectl rollout history
make test                   # unit, regression, integration
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_deployments_static.py`](tests/unit/test_deployments_static.py) | kubeconform strict passes; the selector matches the template and excludes the version; the Service selects the pods and targets a named port; image, pull policy, history limit, change cause and surge settings; non-root, read-only, no token |
| regression | [`tests/regression/test_deployments_render.py`](tests/regression/test_deployments_render.py) | `kustomize build k8s` equals [`golden/k8s.yaml`](tests/regression/golden/k8s.yaml) |
| integration | [`tests/integration/test_deployments_cluster.py`](tests/integration/test_deployments_cluster.py) | on kind: 2 then 3 ready endpoints, `201` for a new order, apply resets replicas to 2, history shows both releases, undo restores 1.0.0 as revision 3 with 2 ReplicaSets |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| Service selector matches no pod (typo, wrong label) | `kubectl get endpointslices -l kubernetes.io/service-name=orders` lists no endpoints; clients get `connection refused` | compare `kubectl get svc orders -o jsonpath='{.spec.selector}'` with `kubectl get pods --show-labels`; the unit test asserts the subset |
| Version label in the selector | the release fails with `spec.selector: Invalid value ... field is immutable` | keep only stable labels in selectors |
| `kubectl scale` then `kubectl apply` | replicas jump back to the file's value (the test shows 3 to 2) | change the file, or leave `replicas` out when an HPA owns it ([05](../05-hpa-autoscaling/)) |
| Bad release | pods crash-loop; with `maxUnavailable: 0` the old pods keep serving and the rollout stalls | `kubectl rollout undo`; [03](../03-probes-and-zero-downtime-rollouts/) adds `progressDeadlineSeconds` and probes that catch it |
| History too short | `undo --to-revision=N` fails with `unable to find specified revision` | raise `revisionHistoryLimit`, or roll forward from Git |
| Two Deployments with overlapping selectors | a Service with those labels sends traffic to the pods of both, and two HPAs on them stop with `AmbiguousSelector`; the Deployments tell their own pods apart only by owner references (the Kubernetes documentation warns not to rely on it) | one selector per workload; label the component |

## Real-world notes

- Most teams never run `kubectl rollout undo` in production: Git is the history, and a rollback is a revert that CD applies (Argo CD, Flux). Undo is still the fastest button in an incident; afterwards Git must catch up or the next sync rolls forward again.
- Pod-to-pod traffic through a ClusterIP Service is balanced per connection, not per request. A gRPC or HTTP/2 client with one long-lived connection sends everything to one pod; such clients need client-side balancing (a headless Service) or a mesh.
- Endpoint updates are eventually consistent: a removed pod can still get new connections for about a second while kube-proxy on every node catches up. [03](../03-probes-and-zero-downtime-rollouts/) measures this and closes the gap with a preStop sleep.
- Large clusters keep `revisionHistoryLimit` low (2 to 5): every old ReplicaSet is an object in etcd and in every controller's cache.
- The recommended `app.kubernetes.io/*` labels are what dashboards, cost tools and `kubectl get -l` filters key on; agree on them early, because changing selector labels later means re-creating workloads.
