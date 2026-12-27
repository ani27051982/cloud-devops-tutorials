# RBAC and ServiceAccounts: one identity per workload, least-privilege Roles proved with `kubectl auth can-i`, and no API token unless a pod asks for one

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), `rbac.authorization.k8s.io/v1` Role and RoleBinding, projected ServiceAccount tokens, kustomize v5.8.3, `curlimages/curl:8.11.1` calling the API server with its own token, the shared `orders:dev` image. Run `make test` from inside this folder.

Builds on [02-configmaps-and-secrets](../02-configmaps-and-secrets/) (the ConfigMaps an identity may or may not read) and pairs with [10-network-policies](../10-network-policies/) (who may reach a pod; this lesson is who may call the API server). Related in engineering-tutorials: [SQL security](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/sql/security) (the same least-privilege idea with GRANT and roles in a database).

![Three ServiceAccounts: config-reader and deployer each have one RoleBinding to one Role, which allows getting orders-config or scaling and rolling out orders; orders has no binding and no token; everything else is Forbidden, but no Role restricts what the orders pod template mounts](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  R[SA config-reader<br/>Job config-check] --> RBR[RoleBinding] --> RR[Role: get configmap<br/>orders-config only]
  D[SA deployer<br/>CI] --> RBD[RoleBinding] --> RD[Role: read deployments, rs, pods<br/>patch orders and orders/scale]
  O[SA orders<br/>no binding, no token]
  RR --> Y[allowed]
  RD --> Y
  R -.orders-flags, list, secrets.-> N[403 Forbidden]
  D -.delete, create, get secrets, exec.-> N
```

## The problem

Before Kubernetes 1.22, every pod got a non-expiring token for its namespace's `default` ServiceAccount mounted at `/var/run/secrets/kubernetes.io/serviceaccount`, whether it needed one or not. Today tokens are short-lived (an hour, refreshed by the kubelet), but they are still mounted by default, and a token is only as dangerous as the permissions behind it. The common shortcuts make that a lot:

- binding `cluster-admin` (or `edit` cluster-wide) to a CI ServiceAccount, because a deploy failed with Forbidden once: a token leaked from CI logs then owns every namespace;
- `resources: ["*"]` with `create`, which includes `pods/exec`, so "manage pods" quietly means "shell into any container and read its environment"; `pods` alone does not include it (nor does `pods/*`, which is no wildcard in RBAC and matches nothing), but whoever can create pods can run anything as any ServiceAccount of the namespace;
- `get secrets` granted for one Secret but written as a `list`, which returns every Secret in the namespace;
- every app sharing the `default` ServiceAccount, so a permission added for one workload applies to all.

Audits of real clusters keep finding the same thing: most ServiceAccounts never call the API, and most that do have far more rights than they use.

## When to use it and when not to

**Use namespaced Roles and RoleBindings when** a workload or a pipeline needs to read or change objects in its own namespace: an operator watching its CRs, a sidecar reading a ConfigMap, CI rolling out one Deployment. Give each its own ServiceAccount and list exact verbs and resources.

**Use something else, or more, when**

- the permission is cluster-wide (nodes, namespaces, CRDs): a ClusterRole bound by a ClusterRoleBinding, reviewed like a production change;
- the same Role is needed in many namespaces: one ClusterRole, bound per namespace with RoleBindings (still namespaced in effect);
- rules depend on field values ("only images from our registry", "replicas at most 10"): RBAC cannot express that; use ValidatingAdmissionPolicy (CEL) or Kyverno/Gatekeeper;
- a pod needs a cloud API, not the Kubernetes API: workload identity (IRSA, GKE Workload Identity, Azure Workload Identity, EKS Pod Identity), which exchanges a projected token for cloud credentials.

## Requirements

**Functional**

- three ServiceAccounts, all with `automountServiceAccountToken: false`; no workload runs as `default`;
- `config-reader` may `get` the ConfigMap `orders-config` and nothing else;
- `deployer` may read Deployments, ReplicaSets and Pods, and `patch`/`update` the Deployment `orders` and its `scale` subresource; it may not create, delete, exec or read Secrets through the API (it can still have the orders pods use a Secret, see "What the deployer Role does not limit");
- `orders` has no RoleBinding and no token in its pods;
- the Job `config-check` runs as `config-reader` with a projected token (`expirationSeconds: 600`) mounted read-only;
- no ClusterRole, no wildcard, no `secrets`, no `escalate`/`bind`/`impersonate`; `resourceNames` never combined with `list`, `watch` or `create`.

**Non-functional (measured on kind)**

- the API server answers 15 `kubectl auth can-i` questions exactly as the 16-case unit matrix predicts, and denies both Roles in other namespaces;
- impersonated as `deployer`, `kubectl scale` and `rollout status` succeed, and `delete`, `get secrets` and `create configmap` are `Forbidden`;
- from inside the cluster, the projected token gets `own=200 other=403 list=403 secrets=403`.

## How it works

| File | What it is |
|---|---|
| [`k8s/serviceaccounts.yaml`](k8s/serviceaccounts.yaml) | `orders`, `config-reader`, `deployer` |
| [`k8s/role-config-reader.yaml`](k8s/role-config-reader.yaml), [`k8s/role-deployer.yaml`](k8s/role-deployer.yaml) | a Role and a RoleBinding each |
| [`k8s/orders.yaml`](k8s/orders.yaml) | orders as ServiceAccount `orders`, no token |
| [`k8s/config-check-job.yaml`](k8s/config-check-job.yaml) | calls the API server with a projected `config-reader` token |
| [`k8s/configmaps.yaml`](k8s/configmaps.yaml) | `orders-config` (readable) and `orders-flags` (not) |

**`resourceNames` narrows only some verbs.**

```yaml
rules:
  - apiGroups: [""]
    resources: ["configmaps"]
    resourceNames: ["orders-config"]
    verbs: ["get"]
```

The authorizer checks the name for `get`, `update`, `patch` and `delete`. A `list` or `watch` request has no name, so a rule with `resourceNames` and `list` either matches nothing or, with a field selector, is easy to misread; `create` has no name yet. The unit test forbids the combination, and the integration test shows `list configmaps` is denied.

**Subresources are separate resources.** `kubectl scale` patches `deployments/scale`, `kubectl exec` creates `pods/exec`, `kubectl logs` gets `pods/log`. The deployer Role names `deployments/scale` explicitly; it can read pods but `create pods/exec` is `no`.

**What the deployer Role does not limit.** RBAC decides on the verb, the resource and the name. It does not read the object. `patch deployments/orders` therefore includes everything in the pod template: the image, the command, the ServiceAccount and the Secrets the pods mount. The kubelet, not the deployer, fetches a mounted Secret, so `get secrets` being Forbidden does not protect it: **whoever can change a Deployment can use every Secret and every ServiceAccount in its namespace**. The integration test shows both answers side by side, Forbidden for `get secret db-password` and accepted (as a server-side dry run) for a template that mounts it and runs as `config-reader`.

`resourceNames` still earns its place: a leaked token reaches one Deployment in one namespace, cannot delete it and leaves a new revision in the history. No Role can go further, because a CI job that may set the image needs `patch` on the same object. What limits the rest:

- **the namespace**: keep Secrets and powerful ServiceAccounts that orders does not need in another namespace; a pod can only use those in its own;
- **admission policy**: a ValidatingAdmissionPolicy (CEL), Kyverno or Gatekeeper sees the object and the user, and can allow only named Secrets, ServiceAccounts and an image registry in the template;
- **GitOps**: CI pushes a commit and holds no cluster credential; Argo CD in the cluster applies what was reviewed ([cicd/07](../../cicd/07-gitops-argocd/));
- **short-lived tokens** (`kubectl create token deployer --duration=15m`), so a leaked one is soon useless.

An external secret store helps with rotation and audit, but not here if it writes ordinary Kubernetes Secrets into the same namespace.

**Subjects without a namespace.** A RoleBinding's ServiceAccount subject with no `namespace` means "in this binding's namespace", so `kubectl apply -n anything -k k8s` works. With a kustomize `namespace:` the subject gets the same namespace; the unit test checks both renders.

**No token by default, one token on purpose.** The ServiceAccounts say `automountServiceAccountToken: false` and the pods repeat it (the pod field wins over the ServiceAccount's). The one pod that needs the API asks for a token explicitly:

```yaml
volumes:
  - name: api-token
    projected:
      sources:
        - serviceAccountToken: {path: token, expirationSeconds: 600}
        - configMap: {name: kube-root-ca.crt, items: [{key: ca.crt, path: ca.crt}]}
        - downwardAPI: {items: [{path: namespace, fieldRef: {fieldPath: metadata.namespace}}]}
```

The token is bound to the pod (invalid once the pod is deleted), expires in 10 minutes and is refreshed by the kubelet. The Job calls four URLs and prints the API server's status codes.

**Asking the authorizer.** `kubectl auth can-i VERB RESOURCE --as=system:serviceaccount:NS:NAME` sends a SelfSubjectAccessReview while the cluster admin impersonates the ServiceAccount; the answer is the real authorizer's. `--list` prints everything an identity may do, which is the quickest review of a Role.

## Run it

```bash
make deploy       # namespace orders-11
make can-i        # yes / no for each identity, then deployer's full list
make as-reader    # reads orders-config, Forbidden on orders-flags
make as-deployer  # scales and rolls out orders, Forbidden on delete
make check-log    # own=200 other=403 list=403 secrets=403
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_rbac_static.py`](tests/unit/test_rbac_static.py) | kubeconform strict; a small RBAC evaluator gives the expected 16-case matrix over the lesson's Roles; no ClusterRoles, wildcards, Secrets or escalation verbs; `resourceNames` never with list, watch or create; subjects follow the binding's namespace in both renders; no automatic token anywhere; the one token is projected, at most an hour and read-only |
| regression | [`tests/regression/test_rbac_render.py`](tests/regression/test_rbac_render.py) | `k8s/` render equals [`golden/k8s.yaml`](tests/regression/golden/k8s.yaml) |
| integration | [`tests/integration/test_rbac_cluster.py`](tests/integration/test_rbac_cluster.py) | on kind: 15 `kubectl auth can-i --as=system:serviceaccount:...` answers; both Roles stop at the namespace; impersonated reads, scale and rollout work and delete, secrets and create are Forbidden; the limit of the deployer Role: `get secret` is Forbidden while a template that mounts the same Secret is accepted; orders pods carry no token volume or mount; the projected token's log is `own=200 other=403 list=403 secrets=403` |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| CI bound to `cluster-admin` | nothing fails, until a leaked token deletes a namespace | a Role per pipeline, bound in the namespaces it deploys to |
| `patch` on a Deployment treated as harmless | nothing fails; `can-i get secrets` says `no` while a patched template may mount any Secret in the namespace | separate namespaces, an admission policy on the pod template, GitOps instead of a CI token |
| Missing subresource | `deployments.apps "orders" is forbidden: ... cannot patch resource "deployments/scale"` | add `deployments/scale` (or `pods/log`, `pods/exec` deliberately) |
| `resourceNames` with `list` | `list` returns Forbidden (or, with field selectors, more than expected) | grant `get` by name; list only when every object may be read |
| Subject namespace wrong | Forbidden although the Role is right; `can-i` says `no` | omit the namespace for same-namespace SAs, or set it to the SA's namespace |
| Token mounted into every pod | an RCE in the app can call the API as its SA | `automountServiceAccountToken: false`, explicit projected tokens where needed |
| Shared `default` ServiceAccount | a permission for one app leaks to all apps in the namespace | one ServiceAccount per workload |
| `escalate`, `bind` or `impersonate` granted | a holder can give itself any Role | keep these verbs out of application Roles; review them like cluster-admin |

## Real-world notes

- `kubectl auth can-i --list --as=...` and tools like `rbac-tool` and `rakkess` are how platform teams review access; many run `can-i` assertions like this lesson's in CI so a widened Role fails a test instead of passing review unnoticed.
- Kubernetes forbids privilege escalation through RBAC itself: you cannot create a Role granting permissions you do not hold unless you have `escalate`, which is why that verb is treated like cluster-admin. The rule covers Roles only: rights gained by running a pod as another ServiceAccount are not checked.
- Operators need cluster-scoped read for their CRDs and namespaced write for what they create; controller-runtime's `+kubebuilder:rbac` markers generate exactly those rules from code (lesson 12 lists them by hand).
- Since 1.24 no long-lived token Secrets are created automatically; when an external system (a CI runner outside the cluster) needs a token, `kubectl create token deployer --duration=15m` mints a short-lived one instead of a Secret that never expires.
