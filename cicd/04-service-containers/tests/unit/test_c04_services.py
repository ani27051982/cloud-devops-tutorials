"""Unit tests for the service-containers lesson: the services block, how steps reach it, and the docker translation.

Author: Animesh Kumar Dubey
"""

from pathlib import Path
from urllib.parse import urlparse

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
WF = cicdkit.load_workflow(LESSON / "workflows" / "integration-db.yml")
s2d = cicdkit.load_module(LESSON / "scripts" / "services_to_docker.py")


def test_actionlint_is_clean():
    out = cicdkit.actionlint_lesson(LESSON)
    assert out.returncode == 0, out.stdout + out.stderr


def test_repository_rules():
    assert cicdkit.rule_problems(WF) == []
    assert cicdkit.job_images(WF["jobs"]["in-container"]) == ["golang:1.27.5-bookworm", "postgres:17.12"]


@pytest.mark.parametrize("job_id,host", [("on-runner", "localhost"), ("in-container", "postgres")])
def test_database_url_matches_the_service(job_id, host):
    job = WF["jobs"][job_id]
    svc = job["services"]["postgres"]
    url = urlparse(job["env"]["DATABASE_URL"])
    env = svc["env"]
    assert (url.username, url.password, url.path.lstrip("/")) == (env["POSTGRES_USER"], env["POSTGRES_PASSWORD"], env["POSTGRES_DB"])
    assert (url.hostname, url.port) == (host, 5432)
    assert s2d.plan(job)["steps_reach"]["postgres"]["host"] == host


def test_health_check_waits_for_the_database_not_the_process():
    for job in WF["jobs"].values():
        options = job["services"]["postgres"]["options"]
        assert '--health-cmd "pg_isready -h 127.0.0.1 -U orders -d orders"' in options
        assert "--health-retries 10" in options


def test_only_the_runner_job_publishes_a_port():
    assert WF["jobs"]["on-runner"]["services"]["postgres"]["ports"] == ["5432:5432"]
    assert "ports" not in WF["jobs"]["in-container"]["services"]["postgres"]


def test_translation():
    p = s2d.plan(WF["jobs"]["on-runner"], prefix="t", host_ports={"5432": "15432"})
    assert p["network"] == ["docker", "network", "create", "t-net"]
    (svc,) = p["services"]
    argv = svc["argv"]
    assert argv[:9] == ["docker", "run", "--detach", "--name", "t-postgres", "--network", "t-net", "--network-alias", "postgres"]
    assert ["--publish", "15432:5432"] == argv[argv.index("--publish"):argv.index("--publish") + 2]
    assert ["--health-cmd", "pg_isready -h 127.0.0.1 -U orders -d orders"] == argv[argv.index("--health-cmd"):argv.index("--health-cmd") + 2]
    assert argv[-1] == "postgres:17.12" and svc["healthcheck"]
    assert p["steps_reach"] == {"postgres": {"host": "localhost", "ports": {"5432": "15432"}}}


def test_translation_edge_cases():
    job = {"services": {"redis": "redis:8.2.2", "off": {"image": ""}, "pg": {"image": "postgres:17.12", "ports": [5432]}}}
    p = s2d.plan(job)
    assert [s["id"] for s in p["services"]] == ["redis", "pg"], "an empty image starts nothing"
    assert p["services"][0]["argv"][-1] == "redis:8.2.2" and not p["services"][0]["healthcheck"]
    assert "--publish" in p["services"][1]["argv"] and "5432" in p["services"][1]["argv"]
    assert p["steps_reach"]["pg"] == {"host": "localhost", "ports": {"5432": None}}, "None: a random host port"


def test_smoke_script_passes_shellcheck():
    out = cicdkit.shellcheck(LESSON / "scripts" / "db-smoke.sh")
    assert out.returncode == 0, out.stdout
