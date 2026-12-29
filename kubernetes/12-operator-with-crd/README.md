# An operator with a CRD: an OrderService API and a Go controller that creates, scales, repairs and garbage-collects orders

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/kubernetes--kubernetes-12-operator-with-crd.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/kubernetes.yml)

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), Go 1.27, controller-runtime v0.25.2 with k8s.io/* v0.37.2, `apiextensions.k8s.io/v1` CRD written by hand, distroless/static for the operator image `orders-operator:dev`, kustomize v5.8.3, the shared `orders:dev` image as what the operator runs. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/) (what the operator creates), [11-rbac-and-service-accounts](../11-rbac-and-service-accounts/) (the operator's ClusterRole) and [03-probes-and-zero-downtime-rollouts](../03-probes-and-zero-downtime-rollouts/) (the readiness the status reports on). Related in engineering-tutorials: [leader-election](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/leader-election) (what `--leader-elect` does when the operator runs more than one replica).

![The user applies an OrderService; the API server validates it against the CRD; the operator watches it and creates a Deployment and a Service it owns](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  U[kubectl apply / patch / scale] --> CR[OrderService orders]
  CRD[CRD orderservices.cdt.example.com] -.validates.-> CR
  CR -->|watch| C[OrderServiceReconciler]
  C -->|CreateOrUpdate + owner ref| D[Deployment orders]
  C -->|CreateOrUpdate + owner ref| S[Service orders]
  D -->|Owns: any change| C
  C -->|status subresource| CR
```

## The problem

Every service in a cluster ends up as the same bundle: a Deployment, a Service, probes, security settings, resource limits, maybe a PDB and an HPA. Copying 150 lines of YAML per service means 30 services carry 30 slightly different versions of the same decisions, and a fix (say, a missing `readOnlyRootFilesystem`) is 30 pull requests. Templating (Helm, kustomize) shares the text, but only at deploy time: once applied, nothing notices that someone ran `kubectl scale deployment orders --replicas=0` at 3 a.m., or that a Service was deleted by hand.

An operator moves that knowledge into the cluster. Teams write a 6-line `OrderService`; a controller turns it into the full bundle and keeps it that way, continuously: drift is reverted within seconds, deleted children come back, and `kubectl get orderservice` shows the state in one line. The cost is real code to own: a controller that runs in the cluster, needs RBAC, versioned APIs and tests like any other service.

## When to use it and when not to

**Use an operator when** the same operational logic applies to many instances and must keep running after deploy: databases (failover, backups), certificates (renewal), platform abstractions ("a service" or "a tenant" as one object), anything where "observe, compare, act" beats a one-time apply.

**Use something else when**

- the resource is applied once and rarely changes: a Helm chart or kustomize base is less code to run;
- you only need defaults or guard rails on existing kinds: admission policies (ValidatingAdmissionPolicy, Kyverno) or a mutating webhook;
- an existing operator already does it (CloudNativePG, cert-manager, Strimzi, Prometheus Operator): use it; writing a database operator is a multi-year project;
- the logic is a workflow with steps and retries, not a desired state: a Job, Argo Workflows or Temporal.

## Requirements

**Functional**

- CRD `orderservices.cdt.example.com`, version `v1alpha1`, namespaced, short name `osvc`; spec `replicas` (0 to 10, default 1), `image` (required), `greeting` (max 100 characters); status `readyReplicas`, `observedGeneration`, `conditions`;
- subresources `status` (only the operator writes it) and `scale` (`kubectl scale orderservice` works);
- for each OrderService the operator creates a Deployment and a Service with the same name, owned by it (controller owner reference), with the replicas, image and `GREETING` from the spec;
- manual changes to owned fields are reverted; a deleted child is recreated; deleting the OrderService deletes both children;
- the operator runs as its own ServiceAccount with a ClusterRole limited to what the code calls: no delete, no Secrets, never writes the OrderService spec.

**Non-functional (measured)**

- Go: `gofmt`, `go vet` and 24 unit tests, 13 of them against controller-runtime's fake client, including "a second reconcile writes nothing";
- on kind: Deployment created within 120 s of the OrderService, `Available=True` with 2 ready replicas, `GET /version` through the operator's Service returns the spec's greeting; replica changes (patch and `kubectl scale`) reach the Deployment within 60 s; a manual scale is reverted within 60 s; `replicas: 11` is rejected by the API server; children are garbage-collected within 120 s of deleting the OrderService.

## How it works

| Path | What it is |
|---|---|
| [`operator/api/v1alpha1/types.go`](operator/api/v1alpha1/types.go) | the Go types, group/version, scheme registration |
| [`operator/api/v1alpha1/deepcopy.go`](operator/api/v1alpha1/deepcopy.go) | deep copy functions, written by hand (controller-gen would generate them) |
| [`operator/internal/controller/orderservice.go`](operator/internal/controller/orderservice.go) | the reconciler |
| [`operator/internal/controller/orderservice_test.go`](operator/internal/controller/orderservice_test.go) | fake-client tests |
| [`operator/main.go`](operator/main.go), [`operator/Dockerfile`](operator/Dockerfile) | the manager and its image |
| [`config/crd/orderservices.yaml`](config/crd/orderservices.yaml) | the CRD, written by hand |
| [`config/operator/`](config/operator/) | namespace, ServiceAccount, ClusterRole and binding, Deployment |
| [`config/samples/orderservice.yaml`](config/samples/orderservice.yaml) | an OrderService |

**The reconcile loop is level-based.** It does not react to "what changed"; it reads the current OrderService and makes the world match, every time:

```go
deploy := &appsv1.Deployment{ObjectMeta: metav1.ObjectMeta{Name: osvc.Name, Namespace: osvc.Namespace}}
op, err := controllerutil.CreateOrUpdate(ctx, r.Client, deploy, func() error {
    mutateDeployment(&osvc, deploy)
    return controllerutil.SetControllerReference(&osvc, deploy, r.Scheme)
})
```

`CreateOrUpdate` gets the object (or starts from an empty one), runs the mutate function, and writes only if the result differs. The mutate function sets only fields the operator owns and spells out every default it touches (probe timeouts, protocol, pull policy); otherwise the API server's defaults would differ from the desired object on every pass and the operator would write on every event. The unit test `TestSecondPassChangesNothing` guards that. The selector is set only on creation because it is immutable.

**Watches decide when the loop runs.**

```go
ctrl.NewControllerManagedBy(mgr).
    For(&v1alpha1.OrderService{}).
    Owns(&appsv1.Deployment{}).
    Owns(&corev1.Service{})
```

`For` queues the OrderService on any change to it; `Owns` queues the owner of a Deployment or Service when that child changes. That is why `kubectl scale deployment/orders --replicas=4` is undone: the Deployment event queues `orders`, and the reconcile writes `replicas: 1` back. Deployment status changes (pods becoming ready) arrive the same way and update the OrderService status.

**Owner references do the deletion.** `SetControllerReference` adds an owner reference with `controller: true` and `blockOwnerDeletion: true`. The operator has no delete permission and no finalizer: when the OrderService is deleted, the garbage collector deletes its children. (`blockOwnerDeletion` needs `update` on `orderservices/finalizers` on clusters with the `OwnerReferencesPermissionEnforcement` admission plugin, so the ClusterRole grants it.)

**Status through its own subresource.** With `subresources.status` in the CRD, a normal update ignores `.status` and `Status().Update` ignores everything else, so the user and the operator never overwrite each other's half. `observedGeneration` tells a reader whether the status describes the latest spec. The `scale` subresource maps `.spec.replicas` and `.status.readyReplicas`, so `kubectl scale` can target an OrderService. An HPA cannot yet: it also needs `labelSelectorPath`, a status field with the pods' label selector as a string, which this CRD leaves out.

**The CRD and the Go types are kept in step by a test.** The CRD is written by hand here so every line can be read; in a kubebuilder project `controller-gen` generates both the CRD and the deep copies from markers in `types.go`. Since nothing generates them here, a unit test compares the CRD's property names with the Go struct's json tags and the CRD default with `DefaultReplicas`.

**What the tests cannot see locally.** The fake client stores objects; it has no Deployment controller, no garbage collector and no schema validation. Those are exactly what the kind test covers, with the operator built from this folder's Dockerfile and loaded into the cluster.

## Run it

```bash
make go-test      # go vet and go test in operator/
make install      # build the image, kind load it, install the CRD and the operator
make deploy       # an OrderService in namespace orders-12
make status       # desired, ready, Available
make scale        # kubectl scale orderservice/orders --replicas=3
make drift        # scale the Deployment by hand; the operator reverts it
make logs
make test
make clean uninstall
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit (Go) | [`operator/internal/controller/orderservice_test.go`](operator/internal/controller/orderservice_test.go), [`operator/api/v1alpha1/deepcopy_test.go`](operator/api/v1alpha1/deepcopy_test.go) | children created with owner references, labels and spec values; status Progressing then Available; spec changes applied; manual edits reverted; deleted child recreated; objects that belong to somebody else left alone; a second pass writes nothing; default replicas; missing object is not an error; deep copies share no memory; types registered |
| unit | [`tests/unit/test_operator_static.py`](tests/unit/test_operator_static.py) | runs `gofmt`, `go vet`, `go test`; module pins; CRD fields equal Go json tags and defaults agree; CRD schema is structural; subresources; kubeconform strict on the install and on the sample against a schema built from the CRD; three invalid samples rejected; ClusterRole covers the controller and nothing more; image, pull policy and Dockerfile shape |
| regression | [`tests/regression/test_operator_render.py`](tests/regression/test_operator_render.py) | `config/crd`, `config/operator`, `config/samples` renders equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_operator_cluster.py`](tests/integration/test_operator_cluster.py) | on kind: builds and loads `orders-operator:dev`, installs CRD and operator; children created with owner references; `Available=True` with 2 ready; greeting reaches the app through the Service; patch to 3 and `kubectl scale` to 1 reconciled; manual scale reverted; `replicas: 11` rejected; children garbage-collected after delete; operator log attached on failure |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| Mutate function leaves server defaults out | operator writes on every event, API server load, `resourceVersion` churn | set every defaulted field you own; test that a second pass writes nothing |
| Missing `Owns()` watch | manual changes and pod readiness are noticed only on the next OrderService edit | `Owns` every child kind |
| RBAC missing a verb | operator log `deployments.apps is forbidden`, status never updates | ClusterRole rules mapped one-to-one from the code (kubebuilder `+kubebuilder:rbac` markers) |
| CRD and Go types drift | fields silently dropped (unknown fields are pruned) or never set | generate both from the types, or test them against each other |
| Status written with `Update` instead of `Status().Update` | status changes ignored when the status subresource is on | always the status client |
| An object with that name exists already and is not ours | operator log `deployment orders: exists already and does not belong to OrderService orders`; their pods keep running | rename one of the two. Do not adopt it silently: that would replace their pods, and deleting the OrderService would delete their Deployment |
| Conflicts on status writes | `the object has been modified` errors in the log | a newer event is queued; return without error (done here) or retry on conflict |
| Two replicas without leader election | both reconcile, fight over writes | `--leader-elect` with a Lease (and RBAC for `coordination.k8s.io` leases) |
| Breaking API change in v1alpha1 | existing objects fail validation after upgrade | add v1beta1 with a conversion webhook; keep a storage version migration plan |

## Real-world notes

- Most operators are scaffolded with kubebuilder or Operator SDK (both on controller-runtime): markers on the Go types generate the CRD, deep copies and RBAC, and envtest runs a real API server and etcd for tests between the fake client and a full cluster.
- Large operators (Prometheus Operator, cert-manager, Crossplane providers) watch tens of thousands of objects; informer cache memory and list/watch load on the API server are the scaling limits, so they filter caches by label or namespace and avoid unnecessary writes.
- Server-side apply (`client.Apply` with a field manager) is increasingly preferred over CreateOrUpdate: the API server tracks which fields each manager owns, so the operator and a human editing other fields do not overwrite each other.
- The operator pattern is a commitment: the CRD is an API others build on. Teams version it (`v1alpha1` to `v1`), document deprecations, and run conversion webhooks, the same as any public API.
