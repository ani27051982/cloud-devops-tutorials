"""Integration test for the GitOps lesson: Argo CD core on kind syncs orders from an in-cluster Git server.

Author: Animesh Kumar Dubey

One test, in order, because each step builds on the last:

1. install Argo CD v3.6.7 core (server-side apply) and the Git server, seeded with
   gitops-repo/apps/orders as the first commit on main;
2. apply the AppProject and the Application: Synced and Healthy at that commit,
   2 ready replicas in c07-orders;
3. drift: `kubectl scale --replicas=0`, and self-heal puts 2 back;
4. a commit in Git (3 replicas), a refresh, and the cluster follows at the new commit;
5. a commit that drops the Service from the kustomization: prune deletes it.
"""

import subprocess
from pathlib import Path

import pytest

import cicdkit
from testkit import kubectl, kubectl_json, require_cluster

LESSON = Path(__file__).resolve().parents[2]
COMMIT = LESSON / "scripts" / "git-commit.sh"
SEED = LESSON / "gitops-repo" / "apps" / "orders"


@pytest.fixture(scope="module")
def argocd():
    require_cluster()
    kubectl("apply", "--server-side", "--force-conflicts", "-k", str(LESSON / "argocd"), timeout=300)
    for crd in ("applications.argoproj.io", "appprojects.argoproj.io"):
        kubectl("wait", "--for=condition=Established", f"crd/{crd}", "--timeout=60s")
    for workload in ("statefulset/argocd-application-controller", "deployment/argocd-repo-server", "deployment/argocd-redis"):
        kubectl("-n", "argocd", "rollout", "status", workload, "--timeout=300s", timeout=400)


@pytest.fixture(scope="module")
def git_server(argocd):
    kubectl("apply", "-f", str(LESSON / "git-server" / "git-server.yaml"))
    seed = ["-n", "c07-git", "create", "configmap", "orders-gitops-seed", *[f"--from-file={p}" for p in sorted(SEED.glob("*.yaml"))]]
    manifest = kubectl(*seed, "--dry-run=client", "-o", "yaml").stdout
    kubectl("apply", "-f", "-", input=manifest)
    kubectl("-n", "c07-git", "rollout", "status", "deployment/git-server", "--timeout=300s", timeout=400)
    kubectl("create", "namespace", "c07-orders", check=False)
    yield
    kubectl("-n", "argocd", "delete", "application", "orders", "--ignore-not-found", "--wait=false", check=False)
    kubectl("-n", "argocd", "delete", "appproject", "orders", "--ignore-not-found", "--wait=false", check=False)
    kubectl("delete", "namespace", "c07-orders", "c07-git", "--ignore-not-found", "--wait=false", check=False)


def head() -> str:
    return kubectl("-n", "c07-git", "exec", "deploy/git-server", "-c", "git-daemon", "--",
                   "git", "-C", "/srv/git/orders.git", "rev-parse", "main").stdout.strip()


def commit(change: str, message: str) -> str:
    out = subprocess.run([str(COMMIT), change, message], text=True, capture_output=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout.strip().splitlines()[-1]


def app_status() -> dict:
    return kubectl_json("-n", "argocd", "get", "application", "orders").get("status", {})


def synced_at(revision: str):
    def check():
        s = app_status()
        ok = (s.get("sync", {}).get("status") == "Synced" and s.get("sync", {}).get("revision") == revision
              and s.get("health", {}).get("status") == "Healthy")
        return s if ok else None
    return check


def deployment() -> dict:
    return kubectl_json("-n", "c07-orders", "get", "deployment", "orders")


def ready(n: int):
    def check():
        d = deployment()
        return d if d["spec"]["replicas"] == n and d.get("status", {}).get("readyReplicas") == n else None
    return check


def test_sync_self_heal_follow_git_and_prune(git_server):
    first = head()
    assert len(first) == 40
    kubectl("apply", "-f", str(LESSON / "argocd-apps" / "project.yaml"), "-f", str(LESSON / "argocd-apps" / "application.yaml"))

    status = cicdkit.wait_until(synced_at(first), timeout=360, interval=3, what="Synced and Healthy at the first commit")
    assert {r["kind"] for r in status["resources"]} == {"Deployment", "Service"}
    cicdkit.wait_until(ready(2), timeout=180, what="2 ready replicas")

    # Drift: someone scales by hand; self-heal restores what Git says.
    # Self-heal may undo the scale within a second, so count spec changes instead of catching replicas: 0.
    generation = deployment()["metadata"]["generation"]
    kubectl("-n", "c07-orders", "scale", "deployment/orders", "--replicas=0")
    healed = cicdkit.wait_until(lambda: (d := ready(2)()) and d["metadata"]["generation"] >= generation + 2 and d,
                                timeout=240, interval=3, what="self-heal back to 2 ready replicas")
    assert healed["spec"]["replicas"] == 2
    cicdkit.wait_until(synced_at(first), timeout=120, what="Synced again after self-heal")

    # A change in Git: 3 replicas. The refresh annotation skips the 3-minute polling interval.
    second = commit("sed -i 's/replicas: 2/replicas: 3/' apps/orders/deployment.yaml", "orders: 3 replicas")
    assert second != first and head() == second
    kubectl("-n", "argocd", "annotate", "application", "orders", "argocd.argoproj.io/refresh=normal", "--overwrite")
    cicdkit.wait_until(synced_at(second), timeout=300, interval=3, what="Synced at the second commit")
    cicdkit.wait_until(ready(3), timeout=180, what="3 ready replicas from Git")

    # Prune: the Service leaves the kustomization, so Argo CD deletes it.
    third = commit("sed -i '/service.yaml/d' apps/orders/kustomization.yaml", "orders: no Service")
    kubectl("-n", "argocd", "annotate", "application", "orders", "argocd.argoproj.io/refresh=normal", "--overwrite")
    status = cicdkit.wait_until(synced_at(third), timeout=300, interval=3, what="Synced at the third commit")
    assert {r["kind"] for r in status["resources"]} == {"Deployment"}
    cicdkit.wait_until(lambda: kubectl("-n", "c07-orders", "get", "service", "orders", check=False).returncode != 0,
                       timeout=120, what="the Service to be pruned")
