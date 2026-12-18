"""Unit tests for the progressive-delivery lesson: the three strategies' manifests and the pinned Argo Rollouts install.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import yaml

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
MANIFESTS = LESSON / "manifests"
cp = cicdkit.load_module(LESSON / "scripts" / "canary_plan.py")


def docs(strategy: str) -> list[dict]:
    return [d for d in yaml.safe_load_all((MANIFESTS / strategy / "orders.yaml").read_text()) if d]


def workload(strategy: str) -> dict:
    return next(d for d in docs(strategy) if d["kind"] in ("Deployment", "Rollout"))


def test_manifests_match_their_schemas():
    text = "".join("---\n" + (MANIFESTS / s / "orders.yaml").read_text() for s in ("rolling", "canary", "bluegreen"))
    out = cicdkit.kubeconform(text, crds=True)
    assert "Valid: 7, Invalid: 0, Errors: 0, Skipped: 0" in out


def test_argo_rollouts_install_is_pinned():
    rendered = cicdkit.kustomize_build(LESSON / "argo-rollouts")
    objects = [d for d in yaml.safe_load_all(rendered) if d]
    images = {c["image"] for d in objects if d["kind"] == "Deployment"
              for c in d["spec"]["template"]["spec"]["containers"]}
    assert images == {"quay.io/argoproj/argo-rollouts:v1.10.2"}
    assert not [i for i in images if i.endswith(":latest")]
    crds = {d["spec"]["names"]["kind"] for d in objects if d["kind"] == "CustomResourceDefinition"}
    assert {"Rollout", "AnalysisTemplate", "AnalysisRun", "Experiment"} <= crds
    namespaced = [d for d in objects if d["kind"] in ("Deployment", "ServiceAccount", "Service", "ConfigMap", "Secret")]
    assert {d["metadata"]["namespace"] for d in namespaced} == {"argo-rollouts"}


def test_same_pod_template_everywhere():
    specs = []
    for s in ("rolling", "canary", "bluegreen"):
        spec = workload(s)["spec"]["template"]["spec"]
        specs.append(yaml.safe_dump(spec))
    assert len(set(specs)) == 1, "only the strategy differs between the three"


def test_rolling_never_drops_below_replicas():
    ru = workload("rolling")["spec"]["strategy"]["rollingUpdate"]
    assert (ru["maxSurge"], ru["maxUnavailable"]) == (1, 0)


def test_canary_steps():
    rollout = workload("canary")
    canary = rollout["spec"]["strategy"]["canary"]
    assert (canary["maxSurge"], canary["maxUnavailable"]) == (1, 0)
    weights = [s["setWeight"] for s in canary["steps"] if "setWeight" in s]
    assert weights == sorted(weights) and weights[-1] < 100
    plan = cp.plan(rollout)
    assert all(p.get("exact", True) for p in plan), "every weight is a whole number of pods"
    assert [p["moves_on"] for p in plan if p["action"] == "pause"] == ["on promote (a person)", "after 15s"]


def test_blue_green_services():
    rollout = workload("bluegreen")
    bg = rollout["spec"]["strategy"]["blueGreen"]
    assert bg["autoPromotionEnabled"] is False
    services = {d["metadata"]["name"]: d for d in docs("bluegreen") if d["kind"] == "Service"}
    assert set(services) == {bg["activeService"], bg["previewService"]}
    for svc in services.values():
        assert svc["spec"]["selector"] == {"app": "orders-bluegreen"}, "the controller adds the pod-template hash"


def test_plan_rejects_unknown_durations():
    import pytest

    with pytest.raises(ValueError, match="unsupported pause duration"):
        cp.seconds("1d")
    assert cp.seconds("2m") == 120 and cp.seconds(5) == 5


def test_promote_script_passes_shellcheck():
    out = cicdkit.shellcheck(LESSON / "scripts" / "promote.sh")
    assert out.returncode == 0, out.stdout
