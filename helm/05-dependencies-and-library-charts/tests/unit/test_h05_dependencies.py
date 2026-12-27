"""Unit tests for the dependencies lesson: library chart rules, file:// builds, conditions and tags.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest
import yaml

import helmkit
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
CHARTS = LESSON / "charts"
ORDER = ["orders-api", "orders-worker", "platform"]


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    return helmkit.build_tree(CHARTS, tmp_path_factory.mktemp("h05"), ORDER)


def names(docs: list[dict]) -> list[str]:
    return sorted(f"{d['kind']}/{d['metadata']['name']}" for d in docs)


def test_common_is_a_library_and_cannot_be_installed():
    meta = yaml.safe_load((CHARTS / "common" / "Chart.yaml").read_text())
    assert meta["type"] == "library"
    assert all(p.name.startswith("_") for p in (CHARTS / "common" / "templates").iterdir())
    bad = helmkit.template(CHARTS / "common", check=False)
    assert bad.returncode != 0 and "library charts are not installable" in bad.stderr


def test_dependencies_use_file_urls_and_pinned_versions():
    for chart in ORDER:
        meta = yaml.safe_load((CHARTS / chart / "Chart.yaml").read_text())
        for dep in meta["dependencies"]:
            assert dep["repository"].startswith("file://../")
            dep_meta = yaml.safe_load((CHARTS / dep["name"] / "Chart.yaml").read_text())
            assert dep["version"] == dep_meta["version"]


def test_platform_conditions_and_tags_are_declared():
    deps = {d["name"]: d for d in yaml.safe_load((CHARTS / "platform" / "Chart.yaml").read_text())["dependencies"]}
    assert deps["orders-api"]["condition"] == "orders-api.enabled"
    assert deps["orders-worker"]["condition"] == "orders-worker.enabled"
    assert all("backend" in d["tags"] for d in deps.values())
    values = yaml.safe_load((CHARTS / "platform" / "values.yaml").read_text())
    for sub in deps:
        assert "enabled" not in values.get(sub, {}), "a condition set in values would make the tags useless"
        assert "enabled" not in yaml.safe_load((CHARTS / sub / "values.yaml").read_text())


def test_building_the_umbrella_before_its_leaves_fails(tmp_path):
    root = helmkit.build_tree(CHARTS, tmp_path, ["platform"])
    bad = helmkit.template(root / "platform", check=False)
    assert bad.returncode != 0 and 'no template "common.deployment"' in bad.stderr


def test_build_creates_archives_and_lock(built):
    assert sorted(p.name for p in (built / "platform" / "charts").glob("*.tgz")) == \
        ["orders-api-0.1.0.tgz", "orders-worker-0.1.0.tgz"]
    lock = yaml.safe_load((built / "platform" / "Chart.lock").read_text())
    assert [d["name"] for d in lock["dependencies"]] == ["orders-api", "orders-worker"]
    assert lock["digest"].startswith("sha256:")
    listing = helmkit.helm("dependency", "list", built / "orders-api").stdout
    assert "common" in listing and "ok" in listing


def test_lint_and_kubeconform(built):
    for chart in ORDER:
        helmkit.lint(built / chart)
    assert "Invalid: 0, Errors: 0" in helmkit.kubeconform(helmkit.render(built / "platform"))


@pytest.mark.parametrize("sets,expected", [
    ({}, ["Deployment/shop-orders-api", "Deployment/shop-orders-worker", "Service/shop-orders-api"]),
    ({"tags.backend": "false"}, []),
    ({"tags.async": "false"}, ["Deployment/shop-orders-api", "Deployment/shop-orders-worker", "Service/shop-orders-api"]),
    ({"orders-worker.enabled": "false"}, ["Deployment/shop-orders-api", "Service/shop-orders-api"]),
    ({"tags.backend": "false", "orders-api.enabled": "true"}, ["Deployment/shop-orders-api", "Service/shop-orders-api"]),
], ids=["default", "tag-off", "one-of-two-tags-off", "condition-off", "condition-beats-tag"])
def test_conditions_and_tags(built, sets, expected):
    assert names(helmkit.render_docs(built / "platform", release="shop", sets=sets)) == expected


def test_umbrella_values_and_globals_reach_the_subcharts(built):
    docs = helmkit.render_docs(built / "platform", release="shop",
                               sets={"orders-api.replicaCount": 4, "global.environment": "prod"})
    api = one(docs, "Deployment", "shop-orders-api")
    worker = one(docs, "Deployment", "shop-orders-worker")
    assert api["spec"]["replicas"] == 4 and worker["spec"]["replicas"] == 1
    for d in (api, worker):
        assert d["metadata"]["labels"]["environment"] == "prod"
        assert d["metadata"]["labels"]["app.kubernetes.io/part-of"] == "orders-platform"


def test_numbers_in_env_keep_every_digit(built, tmp_path):
    """Helm reads each number in a values file as a float64: printed as it is, 12345678 becomes 1.2345678e+07."""
    values = tmp_path / "values.yaml"
    values.write_text("orders-worker: {env: {BIG: 12345678, SHUTDOWN_GRACE_SECONDS: 30, DEBUG: true}}\n")
    worker = one(helmkit.render_docs(built / "platform", release="shop", values=[values]), "Deployment", "shop-orders-worker")
    got = {e["name"]: e["value"] for e in worker["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert got == {"BIG": "12345678", "DEBUG": "true", "GREETING": "hello from the worker", "SHUTDOWN_GRACE_SECONDS": "30"}


def test_the_library_gives_both_apps_the_same_shape(built):
    docs = helmkit.render_docs(built / "platform", release="shop")
    api, worker = by_kind(docs, "Deployment")

    def shape(d):
        c = d["spec"]["template"]["spec"]["containers"][0]
        return (sorted(d["metadata"]["labels"]), sorted(c), c["securityContext"], sorted(c["readinessProbe"]))

    assert shape(api) == shape(worker)
    assert api["metadata"]["labels"]["app.kubernetes.io/component"] == "api"
    assert worker["metadata"]["labels"]["app.kubernetes.io/component"] == "worker"
