"""Lesson 01 unit tests: the rendered Deployment and Service are valid and wired by labels.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import k8slesson as kl
from testkit import one

K8S = Path(__file__).resolve().parents[2] / "k8s"


def rendered():
    return kl.docs(K8S)


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(K8S)))


def test_selector_matches_template_and_skips_version():
    dep = one(rendered(), "Deployment", "orders")
    selector = dep["spec"]["selector"]["matchLabels"]
    labels = dep["spec"]["template"]["metadata"]["labels"]
    assert selector.items() <= labels.items(), "the selector must match the pod template's labels"
    assert "app.kubernetes.io/version" not in selector, "a version in the selector makes every release a new Deployment"


def test_service_selects_the_pods_by_named_port():
    docs = rendered()
    dep, svc = one(docs, "Deployment", "orders"), one(docs, "Service", "orders")
    labels = dep["spec"]["template"]["metadata"]["labels"]
    assert svc["spec"]["type"] == "ClusterIP"
    assert svc["spec"]["selector"].items() <= labels.items()
    port_names = {p["name"] for p in kl.containers(dep)[0]["ports"]}
    assert {p["targetPort"] for p in svc["spec"]["ports"]} <= port_names


def test_image_rollout_and_history_settings():
    dep = one(rendered(), "Deployment", "orders")
    c = kl.containers(dep)[0]
    assert (c["image"], c["imagePullPolicy"]) == ("orders:dev", "IfNotPresent")
    assert dep["spec"]["revisionHistoryLimit"] == 5
    assert dep["metadata"]["annotations"]["kubernetes.io/change-cause"] == "release 1.0.0"
    assert dep["spec"]["strategy"]["rollingUpdate"] == {"maxSurge": 1, "maxUnavailable": 0}
    assert c["readinessProbe"]["httpGet"]["path"] == "/healthz/ready"


def test_pod_runs_locked_down():
    dep = one(rendered(), "Deployment", "orders")
    spec, c = kl.pod_spec(dep), kl.containers(dep)[0]
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert spec["automountServiceAccountToken"] is False
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert c["resources"]["requests"] and c["resources"]["limits"]["memory"]
