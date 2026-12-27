"""Unit tests for check_app.py on the rendered manifests kept as the golden file, and git-commit.sh with a stand-in kubectl.

Author: Animesh Kumar Dubey

The golden file (tests/regression/golden/orders.yaml) is what kustomize renders from
gitops-repo/apps/orders; the regression test keeps it in step, so these tests can use
it without kustomize.
"""

import copy
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
APP_YAML = LESSON / "argocd-apps" / "application.yaml"
PROJECT_YAML = LESSON / "argocd-apps" / "project.yaml"
RENDERED_YAML = LESSON / "tests" / "regression" / "golden" / "orders.yaml"
APP = yaml.safe_load(APP_YAML.read_text())
PROJECT = yaml.safe_load(PROJECT_YAML.read_text())
RENDERED = [d for d in yaml.safe_load_all(RENDERED_YAML.read_text()) if d]
CHECK_PY = LESSON / "scripts" / "check_app.py"
COMMIT = LESSON / "scripts" / "git-commit.sh"
check = cicdkit.load_module(CHECK_PY)


def test_the_application_can_sync():
    assert check.problems(APP, PROJECT, RENDERED) == []


def test_wrong_project_and_manual_sync():
    app = copy.deepcopy(APP)
    app["spec"]["project"] = "default"
    del app["spec"]["syncPolicy"]
    assert check.problems(app, PROJECT, RENDERED) == [
        f"application uses project default, not {PROJECT['metadata']['name']}",
        "sync is manual: changes in Git wait for a person"]


def test_source_destination_and_self_heal():
    app = copy.deepcopy(APP)
    app["spec"]["source"]["repoURL"] = "https://example.invalid/other.git"
    app["spec"]["destination"]["namespace"] = "default"
    app["spec"]["syncPolicy"]["automated"]["selfHeal"] = False
    problems = check.problems(app, PROJECT, RENDERED)
    assert "repository https://example.invalid/other.git is not in the project's sourceRepos" in problems
    assert any(p.startswith("destination ") and p.endswith(" default is not in the project's destinations")
               for p in problems)
    assert "selfHeal is off: manual changes in the cluster stay" in problems


def test_a_missing_target_revision_means_head():
    app = copy.deepcopy(APP)
    del app["spec"]["source"]["targetRevision"]
    assert check.problems(app, PROJECT, RENDERED) == [
        "targetRevision HEAD follows whatever branch the server calls default; name the branch"]


def test_objects_in_another_namespace_and_cluster_scoped_kinds():
    extra = [{"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "cm", "namespace": "kube-system"}},
             {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "reader"}}]
    project = copy.deepcopy(PROJECT)
    project["spec"]["clusterResourceWhitelist"] = [{"group": "", "kind": "Namespace"}]
    problems = check.problems(APP, project, RENDERED + extra)
    assert "ConfigMap cm names namespace kube-system" in problems
    assert "ClusterRole reader is not allowed by the project's resource whitelist" in problems


def test_wildcards_in_the_project():
    assert check.kind_allowed([{"group": "*", "kind": "*"}], "apps", "Deployment")
    assert check.kind_allowed([{"group": "apps", "kind": "Deploy*"}], "apps", "Deployment")
    assert not check.kind_allowed([{"group": "apps", "kind": "StatefulSet"}], "apps", "Deployment")
    assert not check.kind_allowed(None, "", "Service")


CLUSTER_ROLE = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "reader"}}
VOLUME = {"apiVersion": "v1", "kind": "PersistentVolume", "metadata": {"name": "disk"}}


def test_a_project_without_a_cluster_whitelist_allows_no_cluster_scoped_kind():
    """Argo CD: no namespaceResourceWhitelist means every namespaced kind, no clusterResourceWhitelist means none."""
    project = copy.deepcopy(PROJECT)
    del project["spec"]["clusterResourceWhitelist"], project["spec"]["namespaceResourceWhitelist"]
    assert check.problems(APP, project, RENDERED + [CLUSTER_ROLE, VOLUME]) == [
        "ClusterRole reader is not allowed by the project's resource whitelist",
        "PersistentVolume disk is not allowed by the project's resource whitelist"]


def test_a_blacklist_wins_over_the_whitelist():
    project = copy.deepcopy(PROJECT)
    project["spec"]["namespaceResourceBlacklist"] = [{"group": "", "kind": "Service"}]
    project["spec"]["clusterResourceWhitelist"] = [{"group": "*", "kind": "*"}]
    project["spec"]["clusterResourceBlacklist"] = [{"group": "rbac.authorization.k8s.io", "kind": "*"}]
    assert check.problems(APP, project, RENDERED + [CLUSTER_ROLE, VOLUME]) == [
        "Service orders is on the project's resource blacklist",
        "ClusterRole reader is on the project's resource blacklist"]


@pytest.mark.parametrize("patterns,repo,ok", [
    (["*"], "https://git.example/team/orders.git", True),
    (["https://git.example/team/*"], "https://git.example/team/orders.git", True),
    (["https://git.example/*"], "https://git.example/team/orders.git", False),      # * stops at a slash
    (["https://git.example/**"], "https://git.example/team/orders.git", True),
    (["*", "!https://git.example/team/*"], "https://git.example/team/orders.git", False),
    ([], "https://git.example/team/orders.git", False),
])
def test_source_repo_patterns(patterns, repo, ok):
    assert check.repo_allowed(patterns, repo) is ok


@pytest.mark.parametrize("namespaces,ok", [(["c07-*"], True), (["*", "!c07-orders"], False), (["!kube-system"], True), ([], False)])
def test_destination_patterns(namespaces, ok):
    items = [{"server": "https://kubernetes.default.svc", "namespace": n} for n in namespaces]
    assert check.destination_allowed(items, "https://kubernetes.default.svc", "c07-orders") is ok


def run_check(monkeypatch, app_path):
    monkeypatch.setattr(sys, "argv", [str(CHECK_PY), str(app_path), str(PROJECT_YAML), str(RENDERED_YAML)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(CHECK_PY), run_name="__main__")
    return done.value.code


def test_check_app_command_line_passes(monkeypatch, capsys):
    assert run_check(monkeypatch, APP_YAML) == 0
    assert capsys.readouterr().out == (f"{APP['metadata']['name']}: can sync {len(RENDERED)} object(s) "
                                       f"under project {PROJECT['metadata']['name']}\n")


def test_check_app_command_line_lists_problems(tmp_path, monkeypatch, capsys):
    app = copy.deepcopy(APP)
    app["spec"]["syncPolicy"]["automated"]["prune"] = False
    (tmp_path / "app.yaml").write_text(yaml.safe_dump(app))
    assert run_check(monkeypatch, tmp_path / "app.yaml") == 1
    assert capsys.readouterr().out == "prune is off: objects deleted from Git stay in the cluster\n"


# The stand-in kubectl runs the in-pod script with a local sh, against a local bare repository at $GIT_ROOT.
FAKE_KUBECTL = """\
printf '%s\\n' "$*" >"$KUBECTL_LOG"
[ "$1 $2 $3 $4 $5 $6 $7" = "-n c07-git exec deploy/git-server -c git-daemon --" ] || { echo "unexpected: $*" >&2; exit 2; }
shift 7
script="$3"
shift 3
script="${script//\\/srv\\/git\\/orders.git/$GIT_ROOT/orders.git}"
exec sh -c "$script" "$@"
"""


@pytest.fixture
def git_server(tmp_path):
    root = tmp_path / "srv"
    work = tmp_path / "seed"
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}

    def run(*args, cwd=None):
        subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True, env={**os.environ, **env})

    run("git", "init", "-q", "--bare", "-b", "main", str(root / "orders.git"))
    run("git", "init", "-q", "-b", "main", str(work))
    (work / "deployment.yaml").write_text("replicas: 2\n")
    run("git", "add", ".", cwd=work)
    run("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "seed", cwd=work)
    run("git", "push", "-q", str(root / "orders.git"), "main", cwd=work)
    return root, env


def test_git_commit_changes_the_repository_and_prints_the_commit(stub_bin, git_server, tmp_path):
    root, git_env = git_server
    stub_bin.add("kubectl", FAKE_KUBECTL)
    env = stub_bin.env(GIT_ROOT=str(root), KUBECTL_LOG=str(tmp_path / "kubectl.log"), **git_env)
    out = subprocess.run([str(COMMIT), "sed -i 's/replicas: 2/replicas: 3/' deployment.yaml", "orders: 3 replicas"],
                         env=env, text=True, capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr
    sha = out.stdout.strip()
    show = subprocess.run(["git", "--git-dir", str(root / "orders.git"), "show", "--format=%H %s%n%an", "main"],
                          text=True, capture_output=True, check=True, env=env).stdout
    assert show.startswith(f"{sha} orders: 3 replicas\ngitops-lesson\n")
    assert "+replicas: 3" in show
    log = (tmp_path / "kubectl.log").read_text()
    assert log.startswith("-n c07-git exec deploy/git-server -c git-daemon -- sh -c ")
    assert log.rstrip().endswith("git-commit sed -i 's/replicas: 2/replicas: 3/' deployment.yaml orders: 3 replicas")


def test_git_commit_includes_files_the_change_creates(stub_bin, git_server, tmp_path):
    root, git_env = git_server
    stub_bin.add("kubectl", FAKE_KUBECTL)
    env = stub_bin.env(GIT_ROOT=str(root), KUBECTL_LOG=str(tmp_path / "kubectl.log"), **git_env)
    change = "echo 'kind: Ingress' > ingress.yaml; sed -i 's/replicas: 2/replicas: 3/' deployment.yaml"
    out = subprocess.run([str(COMMIT), change, "orders: an Ingress"], env=env, text=True, capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr
    files = subprocess.run(["git", "--git-dir", str(root / "orders.git"), "ls-tree", "--name-only", "main"],
                           text=True, capture_output=True, check=True, env=env).stdout.split()
    assert files == ["deployment.yaml", "ingress.yaml"]


@pytest.mark.parametrize("args", [(), ("true",)])
def test_git_commit_usage(args):
    out = subprocess.run([str(COMMIT), *args], text=True, capture_output=True)
    assert out.returncode != 0 and "usage: git-commit.sh <change command> <message>" in out.stderr
