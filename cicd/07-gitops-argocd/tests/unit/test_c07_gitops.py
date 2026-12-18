"""Unit tests for the GitOps lesson: the pinned Argo CD core install, the Application and its project, the Git server.

Author: Animesh Kumar Dubey
"""

import copy
from pathlib import Path

import pytest
import yaml

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
APP = yaml.safe_load((LESSON / "argocd-apps" / "application.yaml").read_text())
PROJECT = yaml.safe_load((LESSON / "argocd-apps" / "project.yaml").read_text())
GIT = [d for d in yaml.safe_load_all((LESSON / "git-server" / "git-server.yaml").read_text()) if d]
check = cicdkit.load_module(LESSON / "scripts" / "check_app.py")


@pytest.fixture(scope="module")
def rendered() -> list[dict]:
    return [d for d in yaml.safe_load_all(cicdkit.kustomize_build(LESSON / "gitops-repo" / "apps" / "orders")) if d]


def test_manifests_match_their_schemas(rendered):
    text = yaml.safe_dump_all(rendered) + "---\n" + (LESSON / "git-server" / "git-server.yaml").read_text()
    text += "---\n" + (LESSON / "argocd-apps" / "project.yaml").read_text()
    text += "---\n" + (LESSON / "argocd-apps" / "application.yaml").read_text()
    assert "Valid: 7, Invalid: 0, Errors: 0, Skipped: 0" in cicdkit.kubeconform(text, crds=True)


def test_argocd_core_install_is_pinned():
    objects = [d for d in yaml.safe_load_all(cicdkit.kustomize_build(LESSON / "argocd")) if d]
    images = {c["image"] for d in objects if d["kind"] in ("Deployment", "StatefulSet")
              for c in d["spec"]["template"]["spec"]["containers"] + d["spec"]["template"]["spec"].get("initContainers", [])}
    assert "quay.io/argoproj/argocd:v3.6.7" in images
    assert all(cicdkit.image_pinned(i) for i in images), images
    workloads = {d["metadata"]["name"] for d in objects if d["kind"] in ("Deployment", "StatefulSet")}
    assert "argocd-application-controller" in workloads and "argocd-repo-server" in workloads
    assert "argocd-server" not in workloads, "core install: no API server and no UI"
    crds = {d["spec"]["names"]["kind"] for d in objects if d["kind"] == "CustomResourceDefinition"}
    assert crds == {"Application", "AppProject", "ApplicationSet"}
    namespaced = [d for d in objects if d["kind"] in ("Deployment", "StatefulSet", "ConfigMap", "Service", "ServiceAccount")]
    assert {d["metadata"]["namespace"] for d in namespaced} == {"argocd"}


def test_application_can_sync_under_its_project(rendered):
    assert check.problems(APP, PROJECT, rendered) == []


@pytest.mark.parametrize("change,problem", [
    (lambda a, p: a["spec"]["source"].update(repoURL="https://github.com/example/other.git"),
     "repository https://github.com/example/other.git is not in the project's sourceRepos"),
    (lambda a, p: a["spec"]["destination"].update(namespace="kube-system"),
     "destination https://kubernetes.default.svc kube-system is not in the project's destinations"),
    (lambda a, p: p["spec"].update(namespaceResourceWhitelist=[{"group": "apps", "kind": "Deployment"}]),
     "Service orders is not allowed by the project's resource whitelist"),
    (lambda a, p: a["spec"]["syncPolicy"]["automated"].update(selfHeal=False),
     "selfHeal is off: manual changes in the cluster stay"),
    (lambda a, p: a["spec"]["syncPolicy"]["automated"].update(prune=False),
     "prune is off: objects deleted from Git stay in the cluster"),
    (lambda a, p: a["spec"]["source"].update(targetRevision="HEAD"),
     "targetRevision HEAD follows whatever branch the server calls default; name the branch"),
])
def test_check_names_each_mistake(rendered, change, problem):
    app, project = copy.deepcopy(APP), copy.deepcopy(PROJECT)
    change(app, project)
    assert check.problems(app, project, rendered) == [problem]


def test_repo_url_points_at_the_git_server():
    svc = next(d for d in GIT if d["kind"] == "Service")
    host = f"{svc['metadata']['name']}.{svc['metadata']['namespace']}.svc.cluster.local"
    assert APP["spec"]["source"]["repoURL"] == f"git://{host}/orders.git"
    assert svc["spec"]["ports"][0]["port"] == 9418, "git:// has no port in the URL, so the default 9418"


def test_git_server_is_read_only_and_unprivileged():
    deploy = next(d for d in GIT if d["kind"] == "Deployment")
    pod = deploy["spec"]["template"]["spec"]
    assert pod["securityContext"]["runAsNonRoot"] is True and pod["securityContext"]["runAsUser"] == 1000
    (daemon,) = pod["containers"]
    assert daemon["command"][:2] == ["git", "daemon"]
    assert not [a for a in daemon["command"] if "receive-pack" in a], "clients can read but not push"
    assert daemon["securityContext"]["readOnlyRootFilesystem"] is True
    for c in pod["containers"] + pod["initContainers"]:
        assert cicdkit.image_pinned(c["image"])
    assert "daemon.receivepack" not in pod["initContainers"][0]["args"][0]


def test_scripts_pass_shellcheck():
    out = cicdkit.shellcheck(LESSON / "scripts" / "git-commit.sh")
    assert out.returncode == 0, out.stdout
