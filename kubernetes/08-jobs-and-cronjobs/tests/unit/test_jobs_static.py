"""Lesson 08 unit tests: Job completion and failure settings, and the CronJob's schedule policy.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import pytest

import k8slesson as kl
from testkit import by_kind, one

LESSON = Path(__file__).resolve().parents[2]


def jobs():
    return kl.docs(LESSON / "jobs")


def test_kubeconform_strict():
    print(kl.kubeconform(kl.build(LESSON / "k8s")))
    print(kl.kubeconform(kl.build(LESSON / "jobs")))


def test_seed_is_an_indexed_parallel_job_that_retries_inside_the_pod():
    job = one(jobs(), "Job", "seed-orders")
    spec = job["spec"]
    assert (spec["completions"], spec["parallelism"], spec["completionMode"]) == (6, 3, "Indexed")
    script = kl.containers(job)[0]["command"][-1]
    assert "--retry-connrefused" in script and "${JOB_COMPLETION_INDEX}" in script
    assert "-sf" in script.split(), "curl -f turns an HTTP error into a failed pod"


def test_doomed_job_runs_backoff_limit_plus_one_pods():
    spec = one(jobs(), "Job", "doomed")["spec"]
    assert spec["backoffLimit"] + 1 == 3
    assert "exit 1" in spec["template"]["spec"]["containers"][0]["command"][-1]


def test_pod_failure_policy_fails_fast_on_the_exit_code_the_container_uses():
    job = one(jobs(), "Job", "bad-config")
    rule = job["spec"]["podFailurePolicy"]["rules"][0]
    c = kl.containers(job)[0]
    assert rule["action"] == "FailJob"
    assert rule["onExitCodes"]["containerName"] == c["name"]
    assert "exit 42" in c["command"][-1] and 42 in rule["onExitCodes"]["values"]
    assert job["spec"]["podFailurePolicy"]["rules"][1] == {"action": "Ignore",
                                                          "onPodConditions": [{"type": "DisruptionTarget",
                                                                                 "status": "True"}]}


@pytest.mark.parametrize("name", ["seed-orders", "doomed", "bad-config"])
def test_every_job_is_bounded_and_cleaned_up(name):
    spec = one(jobs(), "Job", name)["spec"]
    assert spec["activeDeadlineSeconds"] <= 300 and spec["ttlSecondsAfterFinished"] == 600
    assert spec["template"]["spec"]["restartPolicy"] == "Never"


def test_cronjob_never_overlaps_and_keeps_short_history():
    cj = one(kl.docs(LESSON / "k8s"), "CronJob", "orders-digest")
    spec = cj["spec"]
    assert len(spec["schedule"].split()) == 5
    assert spec["timeZone"] == "Etc/UTC" and spec["concurrencyPolicy"] == "Forbid"
    assert spec["startingDeadlineSeconds"] == 300
    assert (spec["successfulJobsHistoryLimit"], spec["failedJobsHistoryLimit"]) == (3, 1)
    job = spec["jobTemplate"]["spec"]
    assert job["activeDeadlineSeconds"] < 24 * 3600, "a hung run must end before the next one is due"


def test_all_batch_pods_run_non_root():
    docs = kl.docs(LESSON / "jobs") + by_kind(kl.docs(LESSON / "k8s"), "CronJob")
    for d in docs:
        assert kl.pod_spec(d)["securityContext"]["runAsNonRoot"] is True
        assert kl.containers(d)[0]["securityContext"]["readOnlyRootFilesystem"] is True
