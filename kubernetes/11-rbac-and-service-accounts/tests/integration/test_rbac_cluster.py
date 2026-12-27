"""Lesson 11 integration tests on kind: the API server's own answers for each ServiceAccount, and token mounting.

Author: Animesh Kumar Dubey

``kubectl auth can-i --as=system:serviceaccount:<ns>:<name>`` asks the API
server's authorizer, so these are the real RBAC decisions, not a re-implementation.
Impersonated requests then show the same decisions on real objects.
"""

import json
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import kubectl, require_cluster, rollout, wait_for

LESSON = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


@pytest.fixture(scope="module")
def ns():
    with kl.lesson_namespace("k11") as name:
        kl.apply_kustomize(name, LESSON / "k8s")
        rollout(name, "deployment/orders")
        yield name


def sa(ns: str, name: str) -> str:
    return f"--as=system:serviceaccount:{ns}:{name}"


def can_i(ns: str, who: str, *args: str, namespace: str | None = None) -> bool:
    out = kubectl("auth", "can-i", *args, "-n", namespace or ns, sa(ns, who), check=False, timeout=60)
    answer = out.stdout.strip()
    assert answer in ("yes", "no"), f"unexpected can-i output: {out.stdout!r} {out.stderr!r}"
    return answer == "yes"


CASES = [
    ("config-reader", ["get", "configmap/orders-config"], True),
    ("config-reader", ["get", "configmap/orders-flags"], False),
    ("config-reader", ["list", "configmaps"], False),
    ("config-reader", ["get", "secrets"], False),
    ("deployer", ["patch", "deployments.apps/orders"], True),
    ("deployer", ["patch", "deployments.apps/orders", "--subresource=scale"], True),
    ("deployer", ["watch", "deployments.apps"], True),
    ("deployer", ["patch", "deployments.apps/payments"], False),
    ("deployer", ["create", "deployments.apps"], False),
    ("deployer", ["delete", "deployments.apps/orders"], False),
    ("deployer", ["list", "secrets"], False),
    ("deployer", ["create", "pods", "--subresource=exec"], False),
    ("orders", ["get", "configmap/orders-config"], False),
    ("orders", ["list", "pods"], False),
    ("default", ["get", "configmap/orders-config"], False),
]


@pytest.mark.parametrize("who,args,expected", CASES,
                         ids=[f"{c[0]}-{'-'.join(a.lstrip('-') for a in c[1])}" for c in CASES])
def test_can_i(ns, who, args, expected):
    assert can_i(ns, who, *args) is expected


def test_roles_stop_at_the_namespace(ns):
    assert can_i(ns, "config-reader", "get", "configmap/orders-config", namespace="default") is False
    assert can_i(ns, "deployer", "list", "deployments.apps", namespace="kube-system") is False


def test_impersonated_requests(ns):
    out = kubectl("get", "configmap", "orders-config", "-n", ns, sa(ns, "config-reader"),
                  "-o", "jsonpath={.data.GREETING}")
    assert out.stdout == "hello from orders-config"
    denied = kubectl("get", "configmap", "orders-flags", "-n", ns, sa(ns, "config-reader"), check=False)
    assert denied.returncode != 0 and "forbidden" in denied.stderr.lower(), denied.stderr

    kubectl("scale", "deployment/orders", "--replicas=2", "-n", ns, sa(ns, "deployer"))
    kubectl("rollout", "status", "deployment/orders", "-n", ns, "--timeout=180s", sa(ns, "deployer"), timeout=240)
    assert kl.jsonpath(ns, "deployment/orders", "{.status.readyReplicas}") == "2"
    for args in (["delete", "deployment", "orders"], ["get", "secrets"], ["create", "configmap", "x"]):
        denied = kubectl(*args, "-n", ns, sa(ns, "deployer"), check=False)
        assert denied.returncode != 0 and "forbidden" in denied.stderr.lower(), (args, denied.stderr)


def test_rbac_does_not_look_inside_the_pod_template(ns):
    """The limit of the deployer Role: it cannot get a Secret, and may still deploy pods that use it.

    A server-side dry run passes authentication, RBAC and admission and stores nothing,
    so this shows the API server's decision without starting a pod.
    """
    kubectl("create", "secret", "generic", "db-password", "-n", ns, "--from-literal=password=dev-only")
    denied = kubectl("get", "secret", "db-password", "-n", ns, sa(ns, "deployer"), check=False)
    assert denied.returncode != 0 and "forbidden" in denied.stderr.lower(), denied.stderr

    template = {"spec": {"template": {"spec": {
        "serviceAccountName": "config-reader",
        "volumes": [{"name": "db", "secret": {"secretName": "db-password"}}]}}}}
    patch = ["patch", "deployment", "orders", "-n", ns, "--type=strategic", "-p", json.dumps(template),
             "--dry-run=server", "-o", "json"]
    spec = json.loads(kubectl(*patch, sa(ns, "deployer")).stdout)["spec"]["template"]["spec"]
    assert spec["volumes"][0]["secret"]["secretName"] == "db-password"
    assert spec["serviceAccountName"] == "config-reader"

    denied = kubectl(*patch, sa(ns, "config-reader"), check=False)
    assert denied.returncode != 0 and "forbidden" in denied.stderr.lower(), "without patch on the Deployment, no way in"
    assert kl.jsonpath(ns, "deployment/orders", "{.spec.template.spec.serviceAccountName}") == "orders", "nothing stored"


def test_orders_pods_have_no_api_token(ns):
    pods = json.loads(kubectl("get", "pods", "-n", ns, "-l", "app.kubernetes.io/name=orders", "-o", "json").stdout)
    assert pods["items"]
    for pod in pods["items"]:
        spec = pod["spec"]
        assert spec["serviceAccountName"] == "orders"
        for vol in spec.get("volumes") or []:
            sources = vol.get("projected", {}).get("sources", [])
            assert not any("serviceAccountToken" in s for s in sources), f"{pod['metadata']['name']} has a token"
        for c in spec["containers"]:
            mounts = [m["mountPath"] for m in c.get("volumeMounts") or []]
            assert "/var/run/secrets/kubernetes.io/serviceaccount" not in mounts


def test_projected_token_can_do_exactly_what_the_role_says(ns):
    wait_for(ns, "job/config-check", "condition=Complete", timeout="240s")
    log = kubectl("logs", "-n", ns, "job/config-check", timeout=60).stdout
    line = next((ln for ln in log.splitlines() if ln.startswith("own=")), "")
    assert line == "own=200 other=403 list=403 secrets=403", log
