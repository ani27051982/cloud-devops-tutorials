"""Lesson 09 integration tests on kind: Ingress routing through ingress-nginx, and the Gateway API CRDs.

Author: Animesh Kumar Dubey

What is exercised, honestly:
* Ingress: real traffic. ingress-nginx runs on the control-plane node with
  hostPort 80, which kind maps to localhost:8080 on the runner.
* Gateway API: no controller is installed. The test installs the pinned v1.7.0
  CRDs, applies the GatewayClass, Gateway and HTTPRoute (validated by the API
  server's OpenAPI schema and CEL rules), checks that nothing accepted them, and
  that an invalid route is rejected. It does not send traffic through a Gateway.
"""

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

import k8slesson as kl
from testkit import apply_text, kubectl, require_cluster, rollout, sh

LESSON = Path(__file__).resolve().parents[2]
INGRESS = "http://127.0.0.1:8080"


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def get(path: str, host: str) -> tuple[int, str]:
    req = urllib.request.Request(INGRESS + path, headers={"Host": host})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def version_at(path: str, host: str) -> str:
    code, body = get(path, host)
    assert code == 200, f"{host}{path}: {code} {body[:200]}"
    return json.loads(body)["version"]


@pytest.fixture(scope="module")
def ingress_nginx():
    apply_text("ingress-nginx", kl.build(LESSON / "addons" / "ingress-nginx"))
    rollout("ingress-nginx", "deployment/ingress-nginx-controller", timeout="300s")
    node = kubectl("get", "pods", "-n", "ingress-nginx", "-l", "app.kubernetes.io/component=controller",
                   "-o", "jsonpath={.items[0].spec.nodeName}").stdout
    labels = json.loads(kubectl("get", "node", node, "-o", "json").stdout)["metadata"]["labels"]
    assert labels.get("ingress-ready") == "true", f"controller runs on {node}, which has no port mapping"


def test_ingress_host_and_path_routing(ingress_nginx):
    with kl.lesson_namespace("k09") as ns:
        text = kl.build(LESSON / "k8s", namespace=ns)
        # The admission webhook may need a few more seconds after the controller is ready.
        kl.wait_until(lambda: kubectl("apply", "-n", ns, "-f", "-", input=text, check=False).returncode == 0,
                      120, "the Ingress objects to pass the ingress-nginx admission webhook", interval=5)
        rollout(ns, "deployment/orders-v1")
        rollout(ns, "deployment/orders-v2")

        kl.wait_until(lambda: get("/version", "v1.orders.test")[0] == 200, 120, "ingress-nginx to route v1")
        kl.wait_until(lambda: get("/v2/version", "orders.test")[0] == 200, 120, "ingress-nginx to route /v2")
        assert version_at("/version", "v1.orders.test") == "1.0.0"
        assert version_at("/version", "v2.orders.test") == "2.0.0"
        assert version_at("/version", "orders.test") == "1.0.0"
        assert version_at("/v2/version", "orders.test") == "2.0.0", "the /v2 prefix is rewritten away"
        assert get("/version", "unknown.test")[0] == 404, "an unknown host gets the default backend's 404"


def test_gateway_api_objects_are_validated_but_not_served():
    sh("kustomize build {} | kubectl apply --server-side -f -".format(LESSON / "addons" / "gateway-api"),
       timeout=300)
    for crd in ("gatewayclasses", "gateways", "httproutes"):
        kubectl("wait", "--for=condition=Established", f"crd/{crd}.gateway.networking.k8s.io", "--timeout=120s")
    version = kl.jsonpath("default", "crd/httproutes.gateway.networking.k8s.io",
                          "{.metadata.annotations.gateway\\.networking\\.k8s\\.io/bundle-version}")
    assert version == "v1.7.0"

    with kl.lesson_namespace("k09gw") as ns:
        try:
            # The backends only: the Ingress objects claim hosts that the ingress test's namespace
            # may still hold while it is being deleted, and ingress-nginx's webhook refuses duplicates.
            backends = [d for d in yaml.safe_load_all(kl.build(LESSON / "k8s", namespace=ns))
                        if d and d.get("kind") != "Ingress"]
            apply_text(ns, yaml.safe_dump_all(backends))
            kl.apply_kustomize(ns, LESSON / "gateway")
            route = json.loads(kubectl("get", "httproute", "orders", "-n", ns, "-o", "json").stdout)
            weights = [b.get("weight") for b in route["spec"]["rules"][2]["backendRefs"]]
            assert weights == [90, 10]

            # No controller owns the class, so nothing is Accepted or Programmed.
            gc = json.loads(kubectl("get", "gatewayclass", "cdt-lesson-09", "-o", "json").stdout)
            accepted = {c["type"]: c["status"] for c in gc.get("status", {}).get("conditions", [])}
            assert accepted.get("Accepted") != "True", gc.get("status")
            gw = json.loads(kubectl("get", "gateway", "orders", "-n", ns, "-o", "json").stdout)
            gw_status = {c["type"]: c["status"] for c in gw.get("status", {}).get("conditions", [])}
            assert gw_status.get("Programmed") != "True", gw.get("status")

            # The CRD's CEL rules reject a Service backendRef without a port.
            bad = ("apiVersion: gateway.networking.k8s.io/v1\nkind: HTTPRoute\nmetadata: {name: bad}\n"
                   "spec:\n  parentRefs: [{name: orders}]\n  rules:\n  - backendRefs: [{name: orders-v1}]\n")
            out = kubectl("apply", "-n", ns, "--dry-run=server", "-f", "-", input=bad, check=False)
            assert out.returncode != 0 and "Must have port for Service reference" in out.stderr, out.stderr
        finally:
            kubectl("delete", "gatewayclass", "cdt-lesson-09", "--ignore-not-found", check=False)
