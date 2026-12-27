# Kubernetes: workloads, configuration, scheduling, traffic, security and an operator, each proved on kind

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/kubernetes.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/kubernetes.yml) [![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/kubernetes--kubernetes-_lib.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/kubernetes.yml)

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (one control plane, two workers in zones `zone-a` and `zone-b`, [tools/kind/cluster.yaml](../tools/kind/cluster.yaml)), manifests validated with kubeconform v0.8.0 strict against the 1.34.0 schemas, plain kustomize v5.8.3 folders, Go 1.27 with controller-runtime v0.25.2 for the operator. Every lesson deploys the shared `orders:dev` image ([apps/orders](../apps/orders/contract.md)) with `imagePullPolicy: IfNotPresent`. Run one lesson with `make test` inside its folder, or the whole section from the repository root with `make test SECTION=kubernetes`. CI: [.github/workflows/kubernetes.yml](../.github/workflows/kubernetes.yml).

| # | Lesson | What it proves |
|---|---|---|
| 01 | [deployments-and-services](01-deployments-and-services/) | Labels and selectors wire a Service to 2, then 3 ready endpoints; a template change creates a new ReplicaSet and revision, and `rollout undo` brings version 1.0.0 back as revision 3 |
| 02 | [configmaps-and-secrets](02-configmaps-and-secrets/) | Hash-named, immutable generated ConfigMaps roll the pods on every change and can be undone; a mutable plain ConfigMap changes in the API while the running pods keep the old value until restarted |
| 03 | [probes-and-zero-downtime-rollouts](03-probes-and-zero-downtime-rollouts/) | Startup, readiness and liveness probes, a preStop sleep and graceful drain give 0 failed requests out of over 1,000 during a full rollout; removing them makes the same rollout fail requests |
| 04 | [requests-limits-and-qos](04-requests-limits-and-qos/) | Guaranteed, Burstable and BestEffort classes from the same image; cAdvisor shows a CPU limit throttling a busy pod while the unlimited one is never throttled; a memory hog is OOMKilled |
| 05 | [hpa-autoscaling](05-hpa-autoscaling/) | metrics-server on kind feeds an `autoscaling/v2` HPA whose formula and behavior take orders from 1 to at least 3 and never past 5 under load |
| 06 | [pdb-and-topology-spread](06-pdb-and-topology-spread/) | Zone spread places 2 pods per zone; draining a zone's node stops at the PodDisruptionBudget, leaving one pod Pending and `disruptionsAllowed: 0` |
| 07 | [statefulset-postgres](07-statefulset-postgres/) | PostgreSQL as a StatefulSet with a headless Service and a volume per pod: deleting `postgres-0` brings back the same name and volume, and the orders written before are still there |
| 08 | [jobs-and-cronjobs](08-jobs-and-cronjobs/) | An Indexed Job completes indexes 0-5 three at a time; one Job fails with `BackoffLimitExceeded` after 3 pods, another with `PodFailurePolicy` after 1; a CronJob run by hand reports `orders=6` |
| 09 | [ingress-and-gateway-api](09-ingress-and-gateway-api/) | ingress-nginx routes real requests by host and by a rewritten `/v2` path; the same routes as Gateway API objects are validated and stored by the v1.7.0 CRDs, with no controller serving them (stated plainly) |
| 10 | [network-policies](10-network-policies/) | After proving the CNI enforces policy, default deny plus two allows let only a labelled client in the same namespace reach orders; unlabelled and wrongly labelled pods and labelled pods from another namespace cannot get in, and a running pod cannot get out to another namespace (nor to anything but DNS and its own orders), while DNS keeps working. A pod's egress rules start a moment after the pod does, which the lesson explains |
| 11 | [rbac-and-service-accounts](11-rbac-and-service-accounts/) | Three ServiceAccounts with least-privilege Roles: the API server's `kubectl auth can-i` answers match a 16-case matrix, impersonated calls are allowed or Forbidden as designed, the limit is shown too (a Role that may patch a Deployment cannot get a Secret but may deploy pods that mount it), and only one pod carries a token, projected and short-lived |
| 12 | [operator-with-crd](12-operator-with-crd/) | A hand-written OrderService CRD and a controller-runtime operator: fake-client Go tests, then on kind the operator creates owned children, follows spec and `kubectl scale`, reverts drift, is backed by API-server validation and is garbage-collected on delete |

## Test levels

| Level | Needs | Runs in CI job |
|---|---|---|
| unit | kustomize, kubeconform (downloads schemas, so network), Go for lesson 12 | `checks` |
| regression | kustomize | `checks` |
| integration | a kind cluster with `orders:dev` loaded (`make cluster orders-image` from the repository root); Docker for lesson 12's operator image; network for the pinned addons (metrics-server, ingress-nginx, Gateway API CRDs) | `integration` (two parallel jobs: 01-06 and 07-12, one kind cluster each) |

Integration tests create a fresh namespace per test, wait generously (rollouts up to 3 minutes, autoscaling up to 7), and on failure attach `kubectl get all,events`, `describe pods` and pod logs for that namespace to the assertion message. Without a cluster they are skipped on a laptop and fail in CI.

Shared helpers for this section are in [_lib/k8slesson.py](_lib/k8slesson.py) (kustomize build with a namespace overlay, kubeconform, CRD-to-schema conversion, namespace with state dump, in-cluster curl loops and probes, polling with clear timeouts).
