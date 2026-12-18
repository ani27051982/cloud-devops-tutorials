"""Unit tests for the chart anatomy lesson: metadata, lint, schemas and the deployment rules.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import yaml

import helmkit
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"
PROD = LESSON / "values-prod.yaml"


def test_chart_yaml_is_a_v2_application_chart():
    meta = yaml.safe_load((CHART / "Chart.yaml").read_text())
    assert meta["apiVersion"] == "v2"
    assert meta["type"] == "application"
    assert re.fullmatch(r"\d+\.\d+\.\d+", meta["version"]), "chart version must be SemVer"
    assert meta["appVersion"] == "dev", "appVersion is the default image tag (orders:dev)"
    assert meta["kubeVersion"].startswith(">=")


def test_every_file_a_chart_needs_is_there():
    for rel in ["Chart.yaml", "values.yaml", ".helmignore", "templates/_helpers.tpl",
                "templates/deployment.yaml", "templates/service.yaml", "templates/NOTES.txt"]:
        assert (CHART / rel).is_file(), rel


def test_helm_lint_strict_passes_for_default_and_prod_values():
    helmkit.lint(CHART)
    helmkit.lint(CHART, values=[PROD])


def test_rendered_manifests_pass_kubeconform():
    for values in ([], [PROD]):
        out = helmkit.kubeconform(helmkit.render(CHART, values=values))
        assert "Invalid: 0, Errors: 0" in out, out


def test_deployment_rules():
    docs = helmkit.render_docs(CHART, release="orders")
    dep = one(docs, "Deployment")
    pod = dep["spec"]["template"]
    c = pod["spec"]["containers"][0]
    assert c["image"] == "orders:dev"
    assert c["readinessProbe"]["httpGet"]["path"] == "/healthz/ready"
    assert c["livenessProbe"]["httpGet"]["path"] == "/healthz/live"
    assert c["resources"]["limits"]["memory"] == "64Mi"
    assert "cpu" not in c["resources"]["limits"], "no CPU limit: throttling hurts latency more than it saves"
    assert pod["spec"]["securityContext"]["runAsNonRoot"] is True
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert dep["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
    selector = dep["spec"]["selector"]["matchLabels"]
    assert selector.items() <= pod["metadata"]["labels"].items()
    assert "app.kubernetes.io/version" not in selector, "a version in the selector breaks every upgrade"


def test_service_selects_the_pods_and_targets_the_named_port():
    docs = helmkit.render_docs(CHART, release="orders")
    svc, dep = one(docs, "Service"), one(docs, "Deployment")
    assert svc["spec"]["selector"] == dep["spec"]["selector"]["matchLabels"]
    ports = {p["name"] for p in dep["spec"]["template"]["spec"]["containers"][0]["ports"]}
    assert svc["spec"]["ports"][0]["targetPort"] in ports


def test_fullname_drops_the_chart_name_when_the_release_already_has_it():
    assert one(helmkit.render_docs(CHART, release="orders"), "Service")["metadata"]["name"] == "orders"
    assert one(helmkit.render_docs(CHART, release="shop"), "Service")["metadata"]["name"] == "shop-orders"
    # Helm caps release names at 53 characters, so name + "-orders" still fits a 63-character DNS label.
    longest = "a" * 53
    assert len(one(helmkit.render_docs(CHART, release=longest), "Service")["metadata"]["name"]) <= 63
    too_long = helmkit.template(CHART, release="a" * 54, check=False)
    assert too_long.returncode != 0 and "53" in too_long.stderr


def test_values_override_order_file_then_set():
    docs = helmkit.render_docs(CHART, values=[PROD], sets={"replicaCount": 5})
    assert one(docs, "Deployment")["spec"]["replicas"] == 5
    assert len(by_kind(docs, "Deployment")) == 1


def test_kube_version_constraint_refuses_old_clusters():
    bad = helmkit.template(CHART, extra=["--kube-version", "1.29.0"], check=False)
    assert bad.returncode != 0
    assert "kubeVersion" in bad.stderr or "incompatible" in bad.stderr, bad.stderr


def test_notes_tell_the_user_how_to_reach_the_release():
    out = helmkit.helm("install", "orders", str(CHART), "-n", "shop", "--dry-run=client").stdout
    assert "kubectl -n shop port-forward svc/orders 8080:80" in out
    assert "helm rollback orders <revision> -n shop --wait" in out
