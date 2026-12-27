# Ingress and the Gateway API: host and path routing through ingress-nginx, and the same routes as portable Gateway API objects

Author: Animesh Kumar Dubey

> Kubernetes 1.37 on kind v0.33.0 (schemas 1.34.0), ingress-nginx `controller-v1.15.1` (kind provider manifest), Gateway API `v1.7.0` standard CRDs, kustomize v5.8.3, the shared `orders:dev` image run twice as version 1.0.0 and 2.0.0. Run `make test` from inside this folder.

Builds on [01-deployments-and-services](../01-deployments-and-services/) (Services are what both APIs route to). Related in engineering-tutorials: [load-balancing](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/load-balancing) (what the proxy does with each request once it picked a backend) and [api-gateway](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/patterns/api-gateway) (the pattern an edge router implements).

![localhost:8080 reaches ingress-nginx on the control-plane node; two Ingress objects route by host and by /v2 prefix to orders-v1 and orders-v2; a Gateway and HTTPRoute describe the same routes plus a 90/10 split but no controller serves them](docs/architecture.png)

*Rendered by [`../../tools/render_diagrams.py`](../../tools/render_diagrams.py) from [`docs/architecture.yaml`](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  C[curl localhost:8080<br/>Host header] -->|kind maps 8080 to node :80| N[ingress-nginx v1.15.1<br/>control-plane node]
  N --> H[Ingress orders-hosts<br/>v1. / v2. / apex]
  N --> P[Ingress orders-v2-path<br/>/v2 rewritten to /]
  H --> V1[orders-v1<br/>1.0.0]
  H --> V2[orders-v2<br/>2.0.0]
  P --> V2
  G[Gateway orders<br/>class cdt-lesson-09<br/>no controller] -.parentRefs.- R[HTTPRoute orders<br/>header canary, /v2 rewrite, 90/10]
  R -.-> V1
  R -.-> V2
```

## The problem

Every Service of type `LoadBalancer` costs a cloud load balancer: on AWS an NLB or ALB is about $16-22 a month before traffic, so 30 microservices each with their own public endpoint is roughly $600 a month and 30 DNS names, 30 TLS certificates and 30 places to configure timeouts. An edge router puts one load balancer in front and routes by `Host` header and path, so the same 30 services share one IP and one certificate manager.

The `Ingress` API (GA since 1.19) covers only host and path matching. Everything else (rewrites, header matching, canary weights, timeouts, CORS) lives in controller-specific annotations: ingress-nginx alone has well over 100. They are strings, unvalidated by the API server, they apply to every path of the Ingress object they sit on (this lesson needs a second Ingress just to rewrite one path), and none of them move to another controller. In early 2025 the "IngressNightmare" CVEs (CVE-2025-1974, CVSS 9.8) showed that annotations interpolated into nginx config could become remote code execution from inside the cluster. The ingress-nginx project has since been retired upstream; the Kubernetes project's answer is the Gateway API, where header matches, rewrites and weights are typed, validated fields.

## When to use it and when not to

**Use Ingress when** you have an existing ingress-nginx or cloud-controller setup that works, need only host and path routing plus TLS, and want the widest compatibility with charts that ship an `Ingress` template.

**Use the Gateway API when** you start fresh, need header or weight-based routing, want platform and application teams to own different objects (Gateway versus routes), or need TCP, gRPC or TLS passthrough routes as first-class types.

**Use neither when**

- one service needs one public endpoint and nothing else: a `LoadBalancer` Service is simpler;
- traffic is only east-west (service to service): a mesh or plain Services; Gateway API routes can attach to Services for that (GAMMA), but an edge controller is not needed;
- you need a full API management product (developer portal, keys, quotas, monetisation): an API gateway product sits in front of or instead of these.

## Requirements

**Functional**

- `v1.orders.test` routes to orders 1.0.0, `v2.orders.test` to 2.0.0, the apex `orders.test` to 1.0.0;
- `orders.test/v2/...` routes to 2.0.0 with the `/v2` prefix removed (`/v2/version` reaches `/version`);
- an unknown host gets ingress-nginx's default backend 404;
- the HTTPRoute expresses the same apex routes plus `x-canary: true` to v2 and a 90/10 split for everything else, attached to the Gateway's `http-apex` listener;
- every version is pinned: the controller manifest by git tag, the CRD bundle by release, the CRDs carry `bundle-version: v1.7.0`.

**Non-functional (measured on kind)**

- the ingress-nginx controller runs on the node labelled `ingress-ready=true`, the only node with the 80 to 8080 port mapping;
- Ingress objects pass the controller's admission webhook within 120 s of the controller being Ready;
- the Gateway API CRDs reach `Established` within 120 s; an HTTPRoute with a portless Service reference is rejected by a server-side dry run.

## How it works

**What runs and what does not.** Be clear about this before reading on:

- **Ingress is exercised end to end.** The integration test installs ingress-nginx, applies the two Ingress objects and sends real HTTP requests from the runner through `localhost:8080`, asserting which version answers.
- **The Gateway API is only validated, not served.** The test installs the pinned `v1.7.0` CRDs, applies the GatewayClass, Gateway and HTTPRoute, and proves the API server accepted and stored them (OpenAPI schema plus the CRDs' CEL rules, including one that rejects a Service reference without a port). No Gateway controller is installed, so the GatewayClass is never `Accepted`, the Gateway is never `Programmed`, and **no request goes through the HTTPRoute**. The 90/10 split is asserted as configuration, not measured as traffic.

Installing a conformant implementation (Envoy Gateway, Istio, Cilium, NGINX Gateway Fabric, kgateway and others) and pointing `gateway/gatewayclass.yaml` at its `controllerName` is the step that turns these objects into traffic; it is left out to keep the lesson to one controller and one CI job.

| File | What it is |
|---|---|
| [`k8s/orders-v1.yaml`](k8s/orders-v1.yaml), [`k8s/orders-v2.yaml`](k8s/orders-v2.yaml) | the same image as two Deployments and Services, `APP_VERSION` 1.0.0 and 2.0.0 |
| [`k8s/ingress.yaml`](k8s/ingress.yaml) | `orders-hosts` (host routing) and `orders-v2-path` (regex path plus rewrite) |
| [`gateway/`](gateway/) | GatewayClass, Gateway with two listeners, HTTPRoute |
| [`addons/ingress-nginx/`](addons/ingress-nginx/) | the kind provider manifest at `controller-v1.15.1`, patched with `nodeSelector: ingress-ready: "true"` |
| [`addons/gateway-api/`](addons/gateway-api/) | the `v1.7.0` `standard-install.yaml` |

**Why the controller is patched onto one node.** kind only publishes ports for the node that declares `extraPortMappings`; in [`tools/kind/cluster.yaml`](../../tools/kind/cluster.yaml) that is the control-plane node, labelled `ingress-ready=true`. ingress-nginx's kind manifest uses `hostPort: 80`, so the pod must land on that node. Without the nodeSelector the scheduler may put it on a worker and every request to `localhost:8080` is refused; the fixture asserts the node label before any test sends traffic.

**The rewrite needs its own Ingress.** In ingress-nginx, `rewrite-target` and `use-regex` are annotations on the Ingress object, so they apply to all of its paths:

```yaml
metadata:
  name: orders-v2-path
  annotations:
    nginx.ingress.kubernetes.io/use-regex: "true"
    nginx.ingress.kubernetes.io/rewrite-target: /$2
spec:
  rules:
    - host: orders.test
      http:
        paths:
          - path: /v2(/|$)(.*)
            pathType: ImplementationSpecific
```

ingress-nginx merges both Ingress objects for `orders.test` into one nginx server block; the regex location wins for `/v2...`, the `Prefix /` path from `orders-hosts` takes the rest.

**The same routes in the Gateway API** are fields, not annotations, and each rule carries its own filters:

```yaml
rules:
  - matches: [{headers: [{name: x-canary, value: "true"}]}]
    backendRefs: [{name: orders-v2, port: 80}]
  - matches: [{path: {type: PathPrefix, value: /v2}}]
    filters:
      - type: URLRewrite
        urlRewrite: {path: {type: ReplacePrefixMatch, replacePrefixMatch: /}}
    backendRefs: [{name: orders-v2, port: 80}]
  - matches: [{path: {type: PathPrefix, value: /}}]
    backendRefs:
      - {name: orders-v1, port: 80, weight: 90}
      - {name: orders-v2, port: 80, weight: 10}
```

The roles split across objects: a platform team owns the GatewayClass (which controller) and the Gateway (listeners, hostnames, TLS, which namespaces may attach), an application team owns the HTTPRoute and attaches it with `parentRefs` and `sectionName`. The Gateway's `allowedRoutes.namespaces.from: Same` is the guard rail: a route in another namespace cannot attach without the platform team widening it.

**What validation buys.** A typo in an ingress-nginx annotation is accepted by the API server and ignored (or, worse, interpolated) by the controller. The Gateway API CRDs reject bad routes at `kubectl apply`: the integration test sends an HTTPRoute whose `backendRef` has no port and gets `Must have port for Service reference` from the CRD's CEL rule, before any controller sees it. The unit tests do the same statically: kubeconform validates the Gateway objects against the CRD schemas from the CRDs catalog.

## Run it

```bash
make ingress-nginx   # install the pinned controller and wait for it
make deploy          # namespace orders-09: both versions and the Ingress objects
make curl            # v1., v2., apex and /v2 through localhost:8080
make gateway-api     # install the v1.7.0 CRDs (no controller)
make gateway         # apply GatewayClass, Gateway, HTTPRoute and show their status
make test
make clean clean-gateway  # the namespace and the cluster-wide GatewayClass
```

## What the tests prove

| Level | File | What it proves |
|---|---|---|
| unit | [`tests/unit/test_routing_static.py`](tests/unit/test_routing_static.py) | kubeconform strict on `k8s/` and, with the CRDs catalog, on `gateway/`; every Ingress names `ingressClassName: nginx` and existing Services and ports; the rewrite lives on its own Ingress; the HTTPRoute's rules, weights summing to 100 and its listener; addon versions are pinned and the controller is patched onto the `ingress-ready` node |
| regression | [`tests/regression/test_routing_render.py`](tests/regression/test_routing_render.py) | `k8s/` and `gateway/` renders equal [`golden/`](tests/regression/golden/) |
| integration | [`tests/integration/test_routing_cluster.py`](tests/integration/test_routing_cluster.py) | on kind: the controller is on the mapped node; real requests return 1.0.0 for `v1.` and the apex, 2.0.0 for `v2.` and `/v2/version`, 404 for an unknown host; Gateway API CRDs are `Established` at `v1.7.0`, the objects are stored with weights 90/10, nothing is Accepted or Programmed, and a portless backendRef is rejected by the API server |

## Failure modes

| What breaks | How you see it | Fix |
|---|---|---|
| Controller on a node without the port mapping | `curl localhost:8080` connection refused, controller pod Running | `nodeSelector` on `ingress-ready` (the patch here) |
| Missing `ingressClassName` | Ingress has no `ADDRESS`, requests get the default 404 | set the class; do not rely on a default class annotation |
| Ingress applied while the admission webhook starts | `failed calling webhook "validate.nginx.ingress.kubernetes.io"` | retry the apply (the test waits up to 120 s) |
| Rewrite annotation on the shared Ingress | every path of that Ingress loses its prefix, `/orders` breaks | a separate Ingress for the rewritten path, or a Gateway API filter |
| Annotation typo | accepted silently, behaviour unchanged | review and test traffic; the Gateway API validates fields instead |
| Gateway API objects without a controller | GatewayClass `Accepted` stays `Unknown` (`Pending`), no address, no traffic | install a conformant implementation and use its `controllerName` |
| CRD bundle mismatch | controller logs unknown fields or ignores routes; experimental CRDs missing | pin the bundle the controller supports; check `bundle-version` |
| Route in another namespace | `Accepted: False, reason NotAllowedByListeners` on the route | widen `allowedRoutes`, or keep routes next to the Gateway |

## Real-world notes

- ingress-nginx (the Kubernetes project's controller, not F5's NGINX Ingress Controller) was retired upstream; existing installs keep working but stop getting fixes, so migration plans to a Gateway API implementation are now routine. `ingress2gateway` converts Ingress objects plus common annotations into Gateway API resources as a starting point.
- Cloud load balancer controllers implement both: the AWS Load Balancer Controller and GKE's Gateway controller provision a cloud load balancer per Gateway, so the GatewayClass choice is also a billing choice.
- Weighted `backendRefs` are how Argo Rollouts and Flagger drive canaries through the Gateway API: they patch the weights step by step while watching metrics.
- TLS certificates attach at the Gateway listener (`certificateRefs`), and cert-manager can issue them from Gateway objects directly, keeping keys out of application namespaces.
- Gateway API conformance reports are published per implementation and release; check the features you rely on (for example `HTTPRoutePathRewrite`, which is extended, not core) are listed for yours.
