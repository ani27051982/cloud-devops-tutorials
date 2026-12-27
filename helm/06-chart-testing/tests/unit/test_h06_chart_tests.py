"""Unit tests for the chart-testing lesson: helm-unittest suites, the test hook, and ct lint.

Author: Animesh Kumar Dubey

helm-unittest and chart-testing run from their pinned images, so the versions are
the same on a laptop and in CI. helm-unittest writes a __snapshot__ folder, so it
runs on a copy of the chart.
"""

import re
import shutil
from pathlib import Path

import pytest
import yaml

import helmkit
from testkit import ROOT, one, sh

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "charts" / "orders"
UNITTEST_IMAGE = "helmunittest/helm-unittest:4.3.2-1.3.0"
CT_IMAGE = "quay.io/helmpack/chart-testing:v3.13.0"


def unittest(chart: Path, check: bool = True):
    helmkit.docker_or_skip(UNITTEST_IMAGE)
    return sh(["docker", "run", "--rm", *helmkit.docker_user_args(), "-e", "HOME=/tmp",
               "-v", f"{chart}:/apps", UNITTEST_IMAGE, "."], check=check, timeout=300)


def counts(out: str) -> dict:
    return {k: (int(p), int(t)) for k, p, t in re.findall(r"^(Test Suites|Tests):\s+(?:\d+ failed, )?(\d+) passed, (\d+) total",
                                                          out, flags=re.M)}


def test_helm_unittest_suites_pass(tmp_path):
    chart = helmkit.copy_chart(CHART, tmp_path)
    out = unittest(chart).stdout
    assert counts(out) == {"Test Suites": (4, 4), "Tests": (15, 15)}, out


def test_helm_unittest_catches_a_broken_probe(tmp_path):
    chart = helmkit.copy_chart(CHART, tmp_path)
    dep = chart / "templates" / "deployment.yaml"
    dep.write_text(dep.read_text().replace("path: /healthz/ready", "path: /ready"))
    result = unittest(chart, check=False)
    assert result.returncode != 0
    assert "FAIL  deployment" in result.stdout and "/healthz/ready" in result.stdout


def test_every_template_has_a_unit_test_suite():
    tested = set()
    for suite in (CHART / "tests").glob("*_test.yaml"):
        tested |= set(yaml.safe_load(suite.read_text())["templates"])
    templates = {str(p.relative_to(CHART)) for p in (CHART / "templates").rglob("*")
                 if p.is_file() and not p.name.startswith("_")}
    assert templates == tested, f"untested: {sorted(templates - tested)}"


def test_the_test_hook_pod():
    pod = one(helmkit.render_docs(CHART, release="orders"), "Pod")
    assert pod["metadata"]["annotations"]["helm.sh/hook"] == "test"
    spec = pod["spec"]
    assert spec["restartPolicy"] == "Never"
    assert spec["securityContext"]["runAsNonRoot"] is True
    script = spec["containers"][0]["args"][0]
    assert "set -eu" in script and "http://orders:80/version" in script
    assert '"greeting":"hello"' in script
    # Right after an install a node may not route the new Service yet: give up quickly, and try again on any error.
    ready = next(line for line in script.splitlines() if "/healthz/ready" in line)
    assert "--connect-timeout 2" in ready and "--retry-all-errors" in ready


def test_helm_template_skip_tests_drops_the_hook():
    docs = helmkit.render_docs(CHART, extra=["--skip-tests"])
    assert sorted(d["kind"] for d in docs) == ["Deployment", "Service"]


def test_lint_and_kubeconform_for_every_ci_values_file():
    for values in [[], *([v] for v in sorted((CHART / "ci").glob("*-values.yaml")))]:
        helmkit.lint(CHART, values=values)
        assert "Invalid: 0, Errors: 0" in helmkit.kubeconform(helmkit.render(CHART, values=values))


def test_ct_config_points_at_this_chart():
    cfg = yaml.safe_load((LESSON / "ct.yaml").read_text())
    assert cfg["charts"] == ["helm/06-chart-testing/charts/orders"]
    for key in ("chart-yaml-schema", "lint-conf"):
        assert (ROOT / cfg[key]).is_file()
    assert cfg["validate-maintainers"] is False and cfg["check-version-increment"] is False


def test_ct_lint_passes():
    """ct lint: Chart.yaml schema (yamale), yamllint on values files, helm lint per ci/*-values.yaml."""
    helmkit.docker_or_skip(CT_IMAGE)
    # Git refuses to read a checkout owned by another user ("dubious ownership"); ct runs git inside.
    env = ["-e", "GIT_CONFIG_COUNT=1", "-e", "GIT_CONFIG_KEY_0=safe.directory", "-e", "GIT_CONFIG_VALUE_0=*"]
    out = sh(["docker", "run", "--rm", *env, "-v", f"{ROOT}:/repo", "-w", "/repo", CT_IMAGE,
              "ct", "lint", "--config", "helm/06-chart-testing/ct.yaml"], timeout=600)
    text = out.stdout + out.stderr
    assert "All charts linted successfully" in text, text


@pytest.mark.parametrize("name", ["Chart.yaml", "values.yaml"])
def test_inline_comments_have_two_spaces(name):
    """The yamllint rule ct applies (comments.min-spaces-from-content: 2), checked without ct."""
    for line in (CHART / name).read_text().splitlines():
        if "#" in line and not line.lstrip().startswith("#") and '"' not in line.split("#")[0]:
            assert re.search(r"\S  #", line), line
