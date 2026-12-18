"""The Helm section's helpers, run against stand-in helm, kubeconform and docker commands.

Author: Animesh Kumar Dubey

Each stand-in records its arguments (and stdin) and answers from files the
test writes, so these tests show the exact command line every helper builds
without needing Helm, kubeconform or a Docker daemon.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

import helmkit

STAND_IN = r'''#!{python}
import json, os, sys
from pathlib import Path

name = Path(sys.argv[0]).name
args = sys.argv[1:]
state = Path(os.environ["STUB_DIR"])
stdin = sys.stdin.read() if args[-1:] == ["-"] else ""
with open(state / "calls.jsonl", "a") as log:
    log.write(json.dumps({{"tool": name, "args": args, "stdin": stdin, "cwd": os.getcwd()}}) + "\n")
key = "-".join([name, *args[:1]])
for ext, stream in ((".out", sys.stdout), (".err", sys.stderr)):
    f = state / (key + ext)
    if f.exists():
        stream.write(f.read_text())
rc = state / (key + ".rc")
sys.exit(int(rc.read_text()) if rc.exists() else 0)
'''


class StandIns:
    def __init__(self, root: Path):
        self.dir = root
        self.bin = root / "bin"
        self.bin.mkdir(parents=True)
        for tool in ("helm", "kubeconform", "docker"):
            p = self.bin / tool
            p.write_text(STAND_IN.format(python=sys.executable))
            p.chmod(0o755)

    def answer(self, key: str, out: str = "", rc: int = 0, err: str = "") -> None:
        (self.dir / f"{key}.out").write_text(out)
        (self.dir / f"{key}.err").write_text(err)
        (self.dir / f"{key}.rc").write_text(str(rc))

    def calls(self) -> list[dict]:
        log = self.dir / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def argv(self) -> list[list[str]]:
        return [[c["tool"], *c["args"]] for c in self.calls()]


@pytest.fixture
def tools(tmp_path, monkeypatch):
    s = StandIns(tmp_path / "stand-ins")
    monkeypatch.setenv("STUB_DIR", str(s.dir))
    monkeypatch.setenv("PATH", f"{s.bin}{os.pathsep}{os.environ['PATH']}")
    return s



def test_helm_runs_in_the_given_folder_and_fails_loudly(tools, tmp_path):
    assert helmkit.helm("version", cwd=tmp_path).returncode == 0
    assert tools.calls()[0]["cwd"] == str(tmp_path)
    tools.answer("helm-install", rc=1, err="Error: INSTALLATION FAILED\n")
    with pytest.raises(AssertionError, match="command failed \\(1\\): helm install r c(.|\n)*INSTALLATION FAILED"):
        helmkit.helm("install", "r", Path("c"))
    assert helmkit.helm("install", "r", "c", check=False).returncode == 1


def test_template_render_and_render_docs(tools):
    tools.answer("helm-template", "kind: Service\nmetadata: {name: web}\n---\nkind: Deployment\nmetadata: {name: web}\n")
    p = helmkit.template("charts/orders", values=["a.yaml", Path("b.yaml")], sets={"replicas": 3, "image.tag": "v2"},
                         extra=["--show-only", "templates/svc.yaml"])
    assert p.returncode == 0
    assert helmkit.render("charts/orders", release="r1", namespace="ns1").startswith("kind: Service")
    assert [d["kind"] for d in helmkit.render_docs("charts/orders")] == ["Service", "Deployment"]
    tools.answer("helm-template", rc=1, err="Error: values don't meet the specifications of the schema\n")
    assert helmkit.template("charts/orders", check=False).returncode == 1
    assert tools.argv()[:3] == [
        ["helm", "template", "demo", "charts/orders", "--namespace", "demo", "-f", "a.yaml", "-f", "b.yaml",
         "--set", "replicas=3", "--set", "image.tag=v2", "--show-only", "templates/svc.yaml"],
        ["helm", "template", "r1", "charts/orders", "--namespace", "ns1"],
        ["helm", "template", "demo", "charts/orders", "--namespace", "demo"],
    ]


def test_lint_is_strict_unless_told_otherwise(tools):
    helmkit.lint("c")
    helmkit.lint(Path("c"), values=["v.yaml"], sets={"a": "b"}, strict=False)
    tools.answer("helm-lint", rc=1, err="[ERROR] Chart.yaml: version is required\n")
    assert helmkit.lint("c", check=False).returncode == 1
    assert tools.argv() == [["helm", "lint", "c", "--strict"],
                            ["helm", "lint", "c", "-f", "v.yaml", "--set", "a=b"],
                            ["helm", "lint", "c", "--strict"]]


def test_kubeconform_validates_stdin_against_the_pinned_kubernetes_version(tools):
    tools.answer("kubeconform--strict", "Summary: 2 resources found - Valid: 2\n")
    assert helmkit.kubeconform("kind: Service\n") == "Summary: 2 resources found - Valid: 2\n"
    helmkit.kubeconform("kind: Rollout\n", crds=True)
    plain, crds = tools.calls()
    assert plain["args"] == ["-strict", "-summary", "-kubernetes-version", "1.34.0", "-"]
    assert plain["stdin"] == "kind: Service\n"
    assert crds["args"][4:] == ["-schema-location", "default", "-schema-location",
                                "https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/"
                                "{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json", "-"]
    tools.answer("kubeconform--strict", "stdin - Service web is invalid\n", rc=1)
    with pytest.raises(AssertionError, match="Service web is invalid"):
        helmkit.kubeconform("kind: Service\n")


def make_chart(root: Path, name: str) -> Path:
    c = root / name
    (c / "templates").mkdir(parents=True)
    (c / "Chart.yaml").write_text(f"apiVersion: v2\nname: {name}\nversion: 0.1.0\n")
    (c / "templates" / "cm.yaml").write_text("kind: ConfigMap\n")
    (c / "Chart.lock").write_text("lock\n")
    (c / f"{name}-0.1.0.tgz").write_text("old package\n")
    (c / "tmpcharts-123").mkdir()
    (c / "charts").mkdir()
    (c / "charts" / "dep-0.1.0.tgz").write_text("dep\n")
    return c


def test_copy_chart_leaves_packages_and_locks_behind(tmp_path):
    src = make_chart(tmp_path / "src", "orders")
    dst = helmkit.copy_chart(src, tmp_path / "out")
    assert dst == tmp_path / "out" / "orders"
    got = sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*"))
    assert got == ["Chart.yaml", "charts", "templates", "templates/cm.yaml"]


def test_build_tree_copies_without_built_dependencies_and_builds_leaves_first(tools, tmp_path):
    charts = tmp_path / "src" / "charts"
    for name in ("lib", "api", "umbrella"):
        make_chart(charts, name)
    root = helmkit.build_tree(charts, tmp_path / "work", ["lib", "api", "umbrella"])
    assert root == tmp_path / "work" / "charts"
    assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*")) == [
        "api", "api/Chart.yaml", "api/api-0.1.0.tgz", "api/templates", "api/templates/cm.yaml",
        "lib", "lib/Chart.yaml", "lib/lib-0.1.0.tgz", "lib/templates", "lib/templates/cm.yaml",
        "umbrella", "umbrella/Chart.yaml", "umbrella/templates", "umbrella/templates/cm.yaml",
        "umbrella/umbrella-0.1.0.tgz"]
    assert tools.argv() == [["helm", "dependency", "build", str(root / n)] for n in ("lib", "api", "umbrella")]


def test_release_name_is_unique_and_short():
    a, b = helmkit.release_name("h04"), helmkit.release_name("h04")
    assert a != b and a.startswith("h04-") and len(a) == 9


def test_history_reads_the_release_revisions(tools):
    tools.answer("helm-history", json.dumps([{"revision": 1, "status": "superseded"},
                                             {"revision": 2, "status": "deployed"}]))
    assert [r["status"] for r in helmkit.history("rel", "ns")] == ["superseded", "deployed"]
    assert tools.argv() == [["helm", "history", "rel", "-n", "ns", "-o", "json"]]


def test_docker_or_skip_uses_a_local_image_without_pulling(tools):
    helmkit.docker_or_skip("postgres:17.12")
    assert tools.argv() == [["docker", "image", "inspect", "postgres:17.12"]]


def test_docker_or_skip_pulls_a_missing_image(tools):
    tools.answer("docker-image", rc=1)
    helmkit.docker_or_skip("busybox:1.37.0")
    assert tools.argv() == [["docker", "image", "inspect", "busybox:1.37.0"], ["docker", "pull", "-q", "busybox:1.37.0"]]


def test_docker_or_skip_skips_on_a_laptop_and_fails_in_ci_when_the_pull_fails(tools, monkeypatch):
    tools.answer("docker-image", rc=1)
    tools.answer("docker-pull", rc=1, err="  Error response from daemon: " + "x" * 400 + "\n")
    monkeypatch.setattr(helmkit, "IN_CI", False)
    with pytest.raises(pytest.skip.Exception) as e:
        helmkit.docker_or_skip("busybox:1.37.0")
    detail = ("Error response from daemon: " + "x" * 400)[:300]  # the first 300 characters, trimmed
    assert str(e.value.msg) == "cannot pull busybox:1.37.0: " + detail
    monkeypatch.setattr(helmkit, "IN_CI", True)
    with pytest.raises(pytest.fail.Exception, match="cannot pull busybox:1.37.0"):
        helmkit.docker_or_skip("busybox:1.37.0")


def test_docker_user_args(monkeypatch):
    assert helmkit.docker_user_args() == ["--user", f"{os.getuid()}:{os.getgid()}"]
    monkeypatch.delattr(os, "getuid")
    assert helmkit.docker_user_args() == []
