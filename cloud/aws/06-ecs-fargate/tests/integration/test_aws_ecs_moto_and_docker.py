"""Integration: the task definition in Moto's ECS, and the image's health check in Docker.

Author: Animesh Kumar Dubey

Moto stores and returns task definitions, services and tasks (it starts no containers).
The container behaviour ECS relies on (the health check command, the stop timeout) is
checked by running the image with Docker, whose HEALTHCHECK semantics ECS mirrors.
"""

import json
import time

import pytest

import cloudkit
from ecs_lesson import LESSON, load
from testkit import ROOT, docker_build, docker_run, need, sh, wait_http

IMAGE = "orders-ecs:dev"


@pytest.fixture(scope="module")
def image():
    need("docker")
    if sh(["docker", "image", "inspect", "orders:dev"], check=False).returncode != 0:
        docker_build("orders:dev", ROOT / "apps" / "orders" / "go")
    return docker_build(IMAGE, LESSON)


def test_register_and_run_in_moto(moto_endpoint):
    ecs = cloudkit.aws_client("ecs", moto_endpoint)
    td = load("orders")
    ecs.create_cluster(clusterName="shop")
    got = ecs.register_task_definition(**td)["taskDefinition"]
    c = got["containerDefinitions"][0]
    assert (got["cpu"], got["memory"], got["networkMode"]) == ("512", "1024", "awsvpc")
    assert c["healthCheck"] == td["containerDefinitions"][0]["healthCheck"]
    assert c["logConfiguration"]["options"]["mode"] == "non-blocking"
    assert got["revision"] >= 1 and got["taskDefinitionArn"].endswith(f":task-definition/orders:{got['revision']}")

    ec2 = cloudkit.aws_client("ec2", moto_endpoint)  # Moto checks that subnets and groups exist
    vpc = ec2.create_vpc(CidrBlock="10.20.0.0/16")["Vpc"]["VpcId"]
    subnets = [ec2.create_subnet(VpcId=vpc, CidrBlock=f"10.20.{i}.0/24",
                                 AvailabilityZone=f"eu-west-1{az}")["Subnet"]["SubnetId"] for i, az in enumerate("abc")]
    sg = ec2.create_security_group(GroupName="orders-tasks", Description="orders", VpcId=vpc)["GroupId"]
    svc = load("service")
    svc.pop("enableECSManagedTags")
    svc["networkConfiguration"]["awsvpcConfiguration"].update(subnets=subnets, securityGroups=[sg])
    created = ecs.create_service(**svc)["service"]
    assert created["desiredCount"] == 3 and created["launchType"] == "FARGATE"
    assert created["loadBalancers"][0]["containerPort"] == 8080
    # Moto does not echo deploymentConfiguration back; the checker in tests/unit covers it

    run = ecs.run_task(cluster="shop", taskDefinition="orders", launchType="FARGATE", count=2,
                       networkConfiguration=svc["networkConfiguration"])
    assert len(run["tasks"]) == 2 and run["failures"] == []
    listed = ecs.list_tasks(cluster="shop")["taskArns"]
    assert len(listed) >= 2


def test_new_revision_on_every_register(moto_endpoint):
    ecs = cloudkit.aws_client("ecs", moto_endpoint)
    td = load("orders")
    first = ecs.register_task_definition(**td)["taskDefinition"]["revision"]
    td["containerDefinitions"][0]["environment"][1]["value"] = "1.4.3"
    second = ecs.register_task_definition(**td)["taskDefinition"]["revision"]
    assert second == first + 1


def _health(name):
    out = sh(["docker", "inspect", name, "--format", "{{json .State.Health}}"]).stdout
    return json.loads(out)


def _wait_status(name, want, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        h = _health(name)
        if h["Status"] == want:
            return h
        time.sleep(1)
    raise AssertionError(f"{name} health is {_health(name)}, expected {want}")


# fast timings for the test; the command is the image's (= the task definition's)
FAST = ["--health-interval", "2s", "--health-timeout", "1s", "--health-retries", "2", "--health-start-period", "0s"]


def test_health_check_binary_reports_healthy(image):
    with docker_run(image, port=8080, env={"PORT": "8080"}, args=FAST) as c:
        wait_http(f"http://127.0.0.1:{c['port']}/healthz/ready")
        h = _wait_status(c["name"], "healthy")
        assert h["Log"][-1]["ExitCode"] == 0


def test_without_a_start_period_a_slow_start_is_unhealthy(image):
    """Readiness answers 503 for 60 s; with start period 0 the task would be killed and replaced."""
    env = {"PORT": "8080", "STARTUP_DELAY_SECONDS": "60"}
    with docker_run(image, port=8080, env=env, args=FAST) as c:
        h = _wait_status(c["name"], "unhealthy")
        assert h["Log"][-1]["ExitCode"] == 1 and "status 503" in h["Log"][-1]["Output"]


def test_stop_timeout_covers_drain_and_grace(image):
    c0 = load("orders")["containerDefinitions"][0]
    env = {e["name"]: e["value"] for e in c0["environment"]} | {"DRAIN_DELAY_SECONDS": "2", "SHUTDOWN_GRACE_SECONDS": "3"}
    with docker_run(image, port=8080, env=env) as c:
        wait_http(f"http://127.0.0.1:{c['port']}/healthz/ready")
        t0 = time.monotonic()
        sh(["docker", "stop", "-t", str(c0["stopTimeout"]), c["name"]], timeout=120)
        took = time.monotonic() - t0
        code = sh(["docker", "inspect", c["name"], "--format", "{{.State.ExitCode}}"]).stdout.strip()
        assert code == "0" and 2 <= took < c0["stopTimeout"]
