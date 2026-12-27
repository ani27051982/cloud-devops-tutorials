# Network policies: default deny in both directions, then allow one labelled client to reach orders on one port

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0) with kindnet as the CNI (it enforces NetworkPolicy), `networking.k8s.io/v1` NetworkPolicy, kustomize v5.8.3, `curlimages/curl:8.11.1` as the probe pods, the shared `orders:dev` image as the protected service. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/) (the orders Service the policies protect) and pairs with [11-rbac-and-service-accounts](../11-rbac-and-service-accounts/) (who may call the API server, where this lesson is who may call a pod). Related in engineering-tutorials: [api-gateway](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/api-gateway) (the edge control that network policies complement inside the cluster).

![Three callers: a labelled client passes its egress policy and orders' ingress policy and gets 200; an unlabelled pod and a labelled pod in another namespace are dropped by default-deny; every pod may reach CoreDNS on port 53](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  C[client pod<br/>orders-client=true] -->|egress: orders-clients-egress| I[ingress: orders-allow-clients] -->|:8080| O[orders x2]
  S[unlabelled pod] -.dropped by default-deny.-> O
  F[labelled pod<br/>other namespace] -.dropped: rule is same-namespace.-> O
  C & S & F -->|UDP/TCP 53: allow-dns-egress| D[CoreDNS<br/>kube-system]
```

## The problem

Kubernetes networking is flat by default: every pod can open a connection to every other pod in every namespace, and to anything the node can reach. In a cluster of 200 services that is 40,000 allowed service-to-service paths when the architecture diagram has perhaps 400. A single compromised pod (a vulnerable dependency, an exposed debug endpoint) can then scan the cluster, talk to every database on its port, and reach the cloud metadata endpoint at `169.254.169.254` to steal node credentials. Many post-incident reviews of cluster breaches list "no network segmentation" as the step that turned one bad container into a cluster-wide incident.

NetworkPolicy fixes this with allow-lists, but it has sharp edges: a policy that selects nothing changes nothing; a policy for Ingress only leaves egress wide open; default-deny egress without a DNS rule breaks every name lookup (and the symptom, "could not resolve host", hides the cause); and the objects are accepted by every cluster even when the CNI ignores them.

## When to use it and when not to

**Use NetworkPolicy when** a namespace holds anything worth protecting, which is nearly always: start every namespace with default deny in both directions and add one allow per real dependency. It is built into the API, costs nothing beyond what the CNI already does, and the rules live next to the app.

**Use something else, or more, when**

- you need identity-based (mTLS, SPIFFE) rather than label-and-IP-based rules, or rules on HTTP paths and methods: a service mesh (Istio, Linkerd) or Cilium's L7 policies;
- you need cluster-wide guard rails that namespace owners cannot remove (always allow monitoring, never allow metadata): `ClusterNetworkPolicy` from SIG Network (it replaces the earlier `AdminNetworkPolicy` and `BaselineAdminNetworkPolicy`), or CNI-specific cluster policies (Calico `GlobalNetworkPolicy`, `CiliumClusterwideNetworkPolicy`);
- you need egress to external names (`api.stripe.com`): NetworkPolicy only knows CIDRs; use FQDN policies (Cilium, Calico) or an egress gateway.

## Requirements

**Functional**

- `default-deny` selects every pod (`podSelector: {}`) for both Ingress and Egress and allows nothing;
- `allow-dns-egress`: every pod may reach pods labelled `k8s-app: kube-dns` in `kube-system` on UDP and TCP 53, and nothing else in that namespace;
- `orders-allow-clients`: orders accepts TCP 8080 only from pods labelled `orders-client: "true"` in the same namespace;
- `orders-clients-egress`: those clients may connect to orders on TCP 8080; orders itself has no egress except DNS.

**Non-functional (measured on kind)**

- the CNI enforces policy: under a deny-all ingress policy, orders becomes unreachable within 45 s (otherwise the integration tests stop with an explicit message: skipped on a laptop, failed in CI);
- a labelled client gets `200`; an unlabelled pod, a pod labelled `orders-client=yes`, a labelled pod in another namespace (ingress side) and a running pod, labelled or not, calling orders in another namespace (egress side) all get no answer, and none of them fails on DNS. In the same run the labelled client still gets `200` from its own orders.

## How it works

| File | What it is |
|---|---|
| [`k8s/orders.yaml`](k8s/orders.yaml) | orders (2 pods) and its Service, port 80 to pod port 8080 |
| [`k8s/default-deny.yaml`](k8s/default-deny.yaml) | deny everything, both directions |
| [`k8s/allow-dns.yaml`](k8s/allow-dns.yaml) | DNS for every pod |
| [`k8s/allow-orders-clients.yaml`](k8s/allow-orders-clients.yaml) | the two halves of the one allowed connection |

**Default deny is a policy with no rules.**

```yaml
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
```

A pod becomes isolated for a direction as soon as any policy selects it for that direction; then only what some policy allows gets through. Policies never deny, they only add allows, so their order does not matter and a second team's policy can only widen access.

**One peer, two selectors.** The DNS rule is the classic trap:

```yaml
egress:
  - to:
      - namespaceSelector:
          matchLabels: {kubernetes.io/metadata.name: kube-system}
        podSelector:            # same list item: AND
          matchLabels: {k8s-app: kube-dns}
```

With a `-` before `podSelector` it becomes two peers (OR): anything in `kube-system`, or any pod labelled `kube-dns` in this namespace. One character turns "CoreDNS" into "the whole control-plane namespace". The unit test pins the shape. `kubernetes.io/metadata.name` is set by the API server on every namespace, so it is safe to select on.

**Both sides must agree.** With default deny in both directions, the client needs an egress allow and orders needs an ingress allow; either one alone still drops the connection. Ports are the pod's port (8080), not the Service's (80): kube-proxy (or its replacement) rewrites the Service IP and port before the policy is evaluated.

**What "blocked" looks like.** The probe pods print the HTTP code and curl's exit code. `200 0` is success; `000 28` is a timeout, which is how kindnet (and most CNIs) drop packets; `000 6` would be a DNS failure, which the tests treat as a different bug, so a broken DNS rule cannot masquerade as a working deny.

**Proving enforcement first.** The integration test's module fixture deploys orders in a scratch namespace, checks it answers, applies a deny-all ingress policy and waits up to 45 s for it to stop answering. If it never does, every test is skipped with a message naming the cause (in CI it fails, because the cluster there must enforce). Without that check, a cluster with a non-enforcing CNI would fail every "blocked" assertion with a message that blames the policies, when the policies are fine and nothing reads them.

**A new pod is not covered at once.** Policies are applied by the CNI after the pod exists. kindnet's policy engine ([kube-network-policies](https://github.com/kubernetes-sigs/kube-network-policies)) inspects packets only for pod IPs in an nftables set, and it rebuilds that set, at most once per second, after the pod's IP appears in the API. The client's egress is therefore open for a short time after its container starts. An earlier version of this lesson's egress test sent one request from a brand-new pod, got `200`, and blamed the CNI; a pod that keeps asking gets `200` first and then only timeouts. Ingress to orders has no such gap in the tests, because the orders pods have been in the set for a while when the caller appears. So test egress from a pod that is already running, and do not rely on NetworkPolicy alone to hold back code that runs in a container's first second.

## Run it

```bash
make deploy          # namespace orders-10: orders and the four policies
make probe-client    # "200 0"
make probe-stranger  # "000 28": dropped
make probe-foreign   # labelled pod in namespace default: "000 28"
make test
make clean
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_netpol_static.py`](tests/unit/test_netpol_static.py) | kubeconform strict; default-deny is exactly `{}` plus both types; a small evaluator of NetworkPolicy semantics over the lesson's policies gives the expected 9-case allow/deny matrix (client, stranger, other namespace both ways, other port, orders calling out, DNS on UDP and TCP, non-DNS pod in kube-system); policies select the real pod labels and the pod port; the DNS peer has both selectors in one item |
| regression | [`tests/regression/test_netpol_render.py`](tests/regression/test_netpol_render.py) | `k8s/` render equals [`golden/k8s.yaml`](tests/regression/golden/k8s.yaml) |
| integration | [`tests/integration/test_netpol_cluster.py`](tests/integration/test_netpol_cluster.py) | on kind: enforcement detected first (if absent: skipped on a laptop, failed in CI); labelled client `200`; unlabelled and wrongly-labelled pods dropped; a labelled pod in another namespace is dropped by orders' ingress rule; from running pods, neither the labelled client nor an unlabelled pod can reach orders in another namespace, three times in a row, while the client still reaches its own (egress); no blocked result is a DNS failure |

> **What is not tested.** The length of the unprotected window at pod start (it depends on the CNI and on load), other CNIs than kindnet, and egress to addresses outside the cluster. kindnet needs a node kernel with `CONFIG_NFT_QUEUE`: without it the engine logs `initial nftables sync failed`, nothing is enforced, and these tests stop at the enforcement check.

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| Default deny egress without DNS | every client logs `could not resolve host` (curl exit 6), even allowed ones | the `allow-dns-egress` policy; also allow TCP 53 for large answers |
| `- podSelector` as its own list item | far more is allowed than intended, nothing fails | one peer with both selectors; a unit test on the shape |
| Policy on the Service port | allowed client times out | use the container port (or its name) |
| Ingress allowed, egress forgotten | timeout from the client side only after default-deny egress was added | add the matching egress rule for the client |
| CNI does not enforce policies | everything reachable, policies look fine in `kubectl get` | an enforcing CNI; a test that proves enforcement (the fixture here) |
| Probes and node traffic | readiness fails after default deny on some CNIs | most CNIs always allow traffic from the pod's own node (kubelet probes); check yours |
| Egress checked from a pod that just started | the first request gets `200`, later ones time out | test from a running pod; for strict start-up control, have an init container wait until a forbidden address stops answering |
| Label drift | a renamed label silently drops the allow, outage after a refactor | label selectors in tests; policy previews in CI (Cilium `policy-verdict`, Calico `calicoctl`) |

## Real-world notes

- Platform teams usually stamp default-deny plus DNS into every namespace at creation time (a namespace template, Kyverno `generate` rules or Capsule) so application teams only write their allows, and a missing allow fails loudly in staging rather than a missing deny staying silent in production.
- Blocking the cloud metadata endpoint (`169.254.169.254/32` as an `ipBlock` `except`) for every workload that does not need node credentials is one of the cheapest, highest-value egress rules; IRSA, Workload Identity and Pod Identity make it possible for most.
- Large clusters hit the cost side: iptables-based enforcement grows with policies times pods; eBPF dataplanes (Cilium, Calico eBPF) keep it flat, and kindnet's implementation (kube-network-policies) only inspects the first packet of each connection.
- Teams that need to see what a policy would break run it in audit mode first: Cilium's policy audit mode and Calico's staged policies log verdicts without dropping traffic.
