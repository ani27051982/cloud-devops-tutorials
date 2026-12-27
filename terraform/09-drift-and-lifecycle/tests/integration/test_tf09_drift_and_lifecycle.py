"""Lesson 09 integration: drift made outside Terraform, then every lifecycle rule on real Docker objects.

Author: Animesh Kumar Dubey

Needs Docker and the shared image orders:dev (`docker build -t orders:dev apps/orders/go`).
"""

import json
import uuid
from pathlib import Path

import pytest
from testkit import need, sh, wait_http

import tfkit

LESSON = Path(__file__).resolve().parents[2]


def _inspect(name: str) -> dict:
    return json.loads(sh(["docker", "inspect", name]).stdout)[0]


def _version(name: str) -> str:
    port = sh(["docker", "port", name, "8080/tcp"]).stdout.splitlines()[0].rsplit(":", 1)[1]
    _, body = wait_http(f"http://127.0.0.1:{port}/version", timeout=60)
    return json.loads(body)["version"]


@pytest.fixture
def stack(workdir):
    """An applied copy of the lesson; afterwards the protected volume is released and removed by hand."""
    need("docker")
    instance = f"t09-{uuid.uuid4().hex[:6]}"
    tf = tfkit.TF(workdir(LESSON), env={"TF_VAR_instance": instance})
    tf.init()
    tf.apply()
    yield tf, instance
    tf.run("state", "rm", "docker_volume.data", check=False)
    tf.destroy(check=False)
    sh(f"docker ps -aq --filter name={instance}- | xargs -r docker rm -f", check=False)
    sh(["docker", "volume", "rm", "-f", f"{instance}-orders-data"], check=False)


def test_refresh_only_reports_drift_and_apply_reverts_it(stack):
    tf, instance = stack
    name = tf.outputs()["container_name"]
    conf = tf.cwd / "out/orders.conf"
    assert _inspect(name)["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"

    # Two changes nobody made through Terraform.
    sh(["docker", "update", "--restart=no", name])
    conf.write_text("edited by hand\n", encoding="utf-8")

    code, text = tf.plan_exit("-refresh-only")
    assert code == 2 and "Objects have changed outside of Terraform" in text
    drift = tfkit.drift(tf.plan_json("-refresh-only"))
    assert drift["docker_container.orders"] == ["update"]
    assert drift["local_file.rendered_config"] == ["delete"], "the local provider treats an edited file as gone"

    plan = tfkit.changed(tf.plan_json())
    assert plan["local_file.rendered_config"] == ["create"]
    assert "docker_container.orders" in plan, "the normal plan converges the restart policy back"
    tf.run("apply", "-input=false", "-no-color", "tfplan")
    restored = tf.outputs()["container_name"]
    assert _inspect(restored)["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
    assert conf.read_text(encoding="utf-8").startswith(f"container = {instance}-orders-1-0-0-v1")
    code, text = tf.plan_exit()
    assert code == 0 and "No changes." in text


def test_ignore_changes_ignores_new_config_but_does_not_keep_an_edited_file(stack):
    tf, _ = stack
    motd = tf.cwd / "out/motd.txt"
    assert motd.read_text(encoding="utf-8") == "Welcome to orders.\n"
    code, text = tf.plan_exit("-var", "motd=Maintenance at 22:00.")
    assert code == 0 and "No changes." in text, "content is in ignore_changes"

    # An edit on disk is another matter: the provider drops the file from the state, so there is no
    # object left whose changes could be ignored, and the plan creates it again.
    motd.write_text("Maintenance at 22:00.\n", encoding="utf-8")
    assert tfkit.changed(tf.plan_json()) == {"local_file.motd": ["create"]}


def test_create_before_destroy_starts_the_new_container_first(stack):
    tf, instance = stack
    old = tf.outputs()["container_name"]
    volume_created = _inspect(f"{instance}-orders-data")["CreatedAt"]
    assert _version(old) == "1.0.0"

    plan = tf.plan_json("-var", "app_version=1.1.0")
    assert tfkit.changed(plan) == {
        "docker_container.orders": ["create", "delete"],   # create first: create_before_destroy
        "local_file.rendered_config": ["delete", "create"],  # content changes; local files are replaced
    }
    tf.run("apply", "-input=false", "-no-color", "tfplan")
    new = tf.outputs()["container_name"]
    assert new == f"{instance}-orders-1-1-0-v1" and _version(new) == "1.1.0"
    assert sh(["docker", "inspect", old], check=False).returncode != 0, "the old container is gone"
    assert _inspect(f"{instance}-orders-data")["CreatedAt"] == volume_created, "the volume was not touched"


def test_replace_triggered_by_restarts_on_a_config_change(stack):
    tf, _ = stack
    before = _inspect(tf.outputs()["container_name"])["Id"]
    plan = tf.plan_json("-var", "config_version=v2")
    changes = {c["address"]: c for c in plan["resource_changes"]}
    assert changes["terraform_data.config_version"]["change"]["actions"] == ["update"]
    assert changes["docker_container.orders"]["change"]["actions"] == ["create", "delete"]
    assert changes["docker_container.orders"]["action_reason"] == "replace_by_triggers"
    tf.run("apply", "-input=false", "-no-color", "tfplan")
    assert _inspect(tf.outputs()["container_name"])["Id"] != before


def test_prevent_destroy_blocks_destroy_and_a_replacing_rename(stack):
    tf, instance = stack
    p = tf.destroy(check=False)
    text = tfkit.flat(p.stdout + p.stderr)
    assert p.returncode != 0
    assert "Instance cannot be destroyed" in text and "prevent_destroy" in text
    assert sh(["docker", "volume", "inspect", f"{instance}-orders-data"], check=False).returncode == 0

    code, text = tf.plan_exit("-var", "instance=renamed-09")
    assert code == 1 and "Instance cannot be destroyed" in text, "a rename would replace the volume"
