"""Lesson 08 integration test on kind: an Indexed Job, two kinds of failure, and a manual CronJob run.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

import pytest

import k8slesson as kl
from testkit import kubectl, require_cluster, rollout, wait_for

LESSON = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def cluster():
    require_cluster()


def job(ns: str, name: str) -> dict:
    return json.loads(kubectl("get", "job", name, "-n", ns, "-o", "json").stdout)


def condition(j: dict, kind: str) -> dict:
    return next((c for c in j["status"].get("conditions", []) if c["type"] == kind and c["status"] == "True"), {})


def test_jobs_and_a_manual_cronjob_run():
    with kl.lesson_namespace("k08") as ns:
        kl.apply_kustomize(ns, LESSON / "k8s")
        rollout(ns, "deployment/orders")
        kl.apply_kustomize(ns, LESSON / "jobs")

        # 1. Indexed seed: 6 completions, 3 at a time, every index exactly once.
        wait_for(ns, "job/seed-orders", "condition=Complete", timeout="240s")
        seed = job(ns, "seed-orders")
        assert seed["status"]["succeeded"] == 6
        assert seed["status"]["completedIndexes"] == "0-5"

        # 2. A manual run of the CronJob sees the 6 orders.
        kubectl("create", "job", "--from=cronjob/orders-digest", "digest-manual", "-n", ns)
        wait_for(ns, "job/digest-manual", "condition=Complete", timeout="180s")
        logs = kubectl("logs", "-n", ns, "job/digest-manual").stdout
        assert "orders=6" in logs, logs
        owner = job(ns, "digest-manual")["metadata"].get("annotations", {})
        assert owner.get("cronjob.kubernetes.io/instantiate") == "manual"

        # 3. Always failing: first pod plus backoffLimit (2) retries, then BackoffLimitExceeded.
        wait_for(ns, "job/doomed", "condition=Failed", timeout="240s")
        doomed = job(ns, "doomed")
        assert condition(doomed, "Failed")["reason"] == "BackoffLimitExceeded"
        assert doomed["status"]["failed"] == 3

        # 4. Exit code 42 matches the podFailurePolicy: failed after one pod, not seven.
        wait_for(ns, "job/bad-config", "condition=Failed", timeout="180s")
        bad = job(ns, "bad-config")
        assert condition(bad, "Failed")["reason"] == "PodFailurePolicy"
        assert bad["status"]["failed"] == 1
