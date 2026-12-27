"""Unit tests for the templates-and-helpers lesson: required, tpl, range/with, include and checksum rollouts.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

import helmkit
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"
EXAMPLES = sorted((LESSON / "examples").glob("values-*.yaml"))


def checksum(docs: list[dict]) -> str:
    return one(docs, "Deployment")["spec"]["template"]["metadata"]["annotations"]["checksum/config"]


def env(docs: list[dict]) -> list[dict]:
    return one(docs, "Deployment")["spec"]["template"]["spec"]["containers"][0]["env"]


@pytest.mark.parametrize("values", [None, *EXAMPLES], ids=lambda v: v.name if v else "default")
def test_lint_and_kubeconform_for_every_values_file(values):
    vals = [values] if values else []
    helmkit.lint(CHART, values=vals)
    out = helmkit.kubeconform(helmkit.render(CHART, values=vals))
    assert "Invalid: 0, Errors: 0" in out, out


def test_required_fails_the_render_with_a_clear_message():
    bad = helmkit.template(CHART, sets={"image.repository": ""}, check=False)
    assert bad.returncode != 0
    assert "image.repository is required (for example: orders)" in bad.stderr


def test_registry_prefix_and_trailing_slash():
    docs = helmkit.render_docs(CHART, sets={"image.registry": "ghcr.io/acme/", "image.tag": "1.2.3"})
    assert one(docs, "Deployment")["spec"]["template"]["spec"]["containers"][0]["image"] == "ghcr.io/acme/orders:1.2.3"


def test_tpl_renders_template_expressions_inside_values():
    docs = helmkit.render_docs(CHART, release="shop", namespace="prod")
    assert one(docs, "ConfigMap")["data"]["greeting"] == "hello from shop"
    docs = helmkit.render_docs(CHART, values=[LESSON / "examples" / "values-dev.yaml"])
    assert one(docs, "ConfigMap")["data"]["greeting"] == "dev build of orders 0.2.0"


def test_range_over_a_map_is_sorted_by_key():
    docs = helmkit.render_docs(CHART, values=[LESSON / "examples" / "values-prod.yaml"])
    names = [e["name"] for e in env(docs)]
    assert names == ["APP_VERSION", "GREETING", "DRAIN_DELAY_SECONDS", "SHUTDOWN_GRACE_SECONDS"]
    assert all(isinstance(e.get("value", ""), str) for e in env(docs)), "numbers must be quoted strings"
    flags = [k for k in one(docs, "ConfigMap")["data"] if k.startswith("feature.")]
    assert flags == sorted(flags)


def test_numbers_from_a_values_file_keep_every_digit(tmp_path):
    """Helm reads each number in a values file as a float64: printed as it is, 12345678 becomes 1.2345678e+07."""
    values = tmp_path / "values.yaml"
    values.write_text('extraEnv: {BIG: 12345678, MILLION: 1000000, RATIO: 0.5, DEBUG: true, PIN: "007", QUOTE: \'a "b"\'}\n')
    got = {e["name"]: e["value"] for e in env(helmkit.render_docs(CHART, values=[values])) if "value" in e}
    del got["APP_VERSION"]
    assert got == {"BIG": "12345678", "MILLION": "1000000", "RATIO": "0.5", "DEBUG": "true", "PIN": "007", "QUOTE": 'a "b"'}


def test_with_leaves_out_empty_blocks():
    spec = one(helmkit.render_docs(CHART), "Deployment")["spec"]["template"]["spec"]
    assert "nodeSelector" not in spec and "tolerations" not in spec
    prod = one(helmkit.render_docs(CHART, values=[LESSON / "examples" / "values-prod.yaml"]), "Deployment")
    assert prod["spec"]["template"]["spec"]["nodeSelector"] == {"kubernetes.io/os": "linux"}


def test_nested_range_uses_root_scope_for_the_service_name():
    docs = helmkit.render_docs(CHART, release="shop", values=[LESSON / "examples" / "values-prod.yaml"])
    ing = one(docs, "Ingress")
    paths = [(r["host"], p["path"], p["backend"]["service"]["name"])
             for r in ing["spec"]["rules"] for p in r["http"]["paths"]]
    assert paths == [("orders.example.com", "/orders", "shop-orders"),
                     ("orders.example.com", "/version", "shop-orders"),
                     ("api.example.com", "/", "shop-orders")]
    assert not by_kind(helmkit.render_docs(CHART), "Ingress")


def test_checksum_changes_with_config_and_only_with_config():
    base = checksum(helmkit.render_docs(CHART))
    assert len(base) == 64
    assert checksum(helmkit.render_docs(CHART, sets={"replicaCount": 5})) == base
    assert checksum(helmkit.render_docs(CHART, sets={"service.port": 8081})) == base
    assert checksum(helmkit.render_docs(CHART, sets={"config.greeting": "hi"})) != base
    assert checksum(helmkit.render_docs(CHART, sets={"config.featureFlags.newPricing": "true"})) != base


def test_greeting_comes_from_the_configmap_not_a_literal():
    docs = helmkit.render_docs(CHART, release="orders")
    greeting = next(e for e in env(docs) if e["name"] == "GREETING")
    assert greeting["valueFrom"]["configMapKeyRef"]["name"] == one(docs, "ConfigMap")["metadata"]["name"]
