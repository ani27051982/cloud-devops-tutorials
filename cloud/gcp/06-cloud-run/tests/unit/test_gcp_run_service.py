"""Unit: the Cloud Run service checks, sizes, capacity and the probe replay.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from run_lesson import container, load
from run_lesson.checks import capacity, check_service, gib
from run_lesson.probes import run

SVC = load()


def codes(svc):
    return [p.split()[0] for p in check_service(svc)]


def test_lesson_service_is_clean():
    assert check_service(SVC) == []


def test_first_draft_hits_14_rules():
    assert codes(load("first-draft")) == [f"CR{i:03d}" for i in range(1, 16) if i != 5]


def edit(fn):
    svc = copy.deepcopy(SVC)
    fn(svc)
    return codes(svc)


def test_probe_ports_follow_container_port():
    assert edit(lambda s: container(s)["ports"][0].update(containerPort=8080)) == ["CR005", "CR005"]


def test_startup_budget():
    assert edit(lambda s: container(s)["startupProbe"].update(failureThreshold=10)) == ["CR006"]


def test_shutdown_must_fit_in_ten_seconds():
    def slow(s):
        next(e for e in container(s)["env"] if e["name"] == "SHUTDOWN_GRACE_SECONDS")["value"] = "12"

    assert edit(slow) == ["CR008"]


@pytest.mark.parametrize("cpu,mem,conc,want", [
    ("1", "512Mi", 80, []), ("0.5", "512Mi", 1, []), ("0.5", "512Mi", 80, ["CR010"]),
    ("2", "8Gi", 80, []), ("1", "8Gi", 80, ["CR011"]), ("2", "16Gi", 80, ["CR011"]), ("4", "16Gi", 80, []),
    ("6", "28Gi", 80, ["CR011"]), ("8", "28Gi", 80, []), ("0.5", "2Gi", 1, ["CR011"]), ("0.25", "1Gi", 1, ["CR011"]),
    ("1000m", "512Mi", 80, []), ("500m", "512Mi", 80, ["CR010"]),  # the spelling of `gcloud run services describe`
])
def test_cpu_memory_and_concurrency(cpu, mem, conc, want):
    def size(s):
        container(s)["resources"]["limits"] = {"cpu": cpu, "memory": mem}
        s["spec"]["template"]["spec"]["containerConcurrency"] = conc

    assert edit(size) == want


def test_memory_units():
    assert gib("512Mi") == 0.5 and gib("2Gi") == 2
    with pytest.raises(ValueError):
        gib("2G")


def test_capacity_commitments():
    c = capacity(SVC)
    assert c["max_in_flight"] == 1600 and c["db_connections_at_max"] == 200 and c["always_on_vcpu"] == 1.0


def scripted(*codes_):
    it = iter(codes_)
    return lambda url, timeout: next(it)


def test_probe_replay():
    p = container(SVC)["startupProbe"]
    assert run(p, "http://x", get=scripted(0, 503, 200), sleep=lambda s: None) == (True, [0, 503, 200])
    live = container(SVC)["livenessProbe"]
    assert run(live, "http://x", get=scripted(503, 503, 503), sleep=lambda s: None) == (False, [503, 503, 503])
