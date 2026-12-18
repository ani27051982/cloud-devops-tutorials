"""Lesson 02 integration: the index-shift problem, sensitive values, dynamic blocks on a real container.

Author: Animesh Kumar Dubey

The container test needs Docker and the shared image orders:dev
(`docker build -t orders:dev apps/orders/go`, done by the workflow).
"""

import json
import secrets
import stat
from pathlib import Path

from testkit import need, sh, wait_http

import tfkit

LESSON = Path(__file__).resolve().parents[2]


def _token() -> str:
    return "tok-" + secrets.token_hex(16)


def test_removing_a_middle_user_shifts_count_but_not_for_each(workdir):
    tf = tfkit.TF(workdir(LESSON), env={"TF_VAR_api_token": _token(), "TF_VAR_enable_container": "false"})
    tf.init()
    tf.apply("-var", 'users=["alice","bob","carol"]')

    plan = tf.plan_json("-var", 'users=["alice","carol"]')
    # count: "carol" moves from [2] to [1]; [1] is replaced, [2] destroyed -> 2 resources touched.
    # for_each: only ["bob"] is destroyed -> 1 resource touched.
    assert tfkit.changed(plan) == {
        "local_file.by_count[1]": ["delete", "create"],
        "local_file.by_count[2]": ["delete"],
        'local_file.by_each["bob"]': ["delete"],
    }
    tf.run("apply", "-input=false", "-no-color", "tfplan")
    assert (tf.cwd / "out/count/1.txt").read_text() == "carol"
    assert sorted(p.name for p in (tf.cwd / "out/each").iterdir()) == ["alice.txt", "carol.txt"]
    tf.destroy("-var", 'users=["alice","carol"]')


def test_sensitive_is_hidden_in_plan_and_outputs_but_clear_in_state(workdir):
    token = _token()
    tf = tfkit.TF(workdir(LESSON), env={"TF_VAR_api_token": token, "TF_VAR_enable_container": "false"})
    tf.init()
    p = tf.run("plan", "-input=false", "-no-color")
    assert token not in p.stdout
    assert "(sensitive value)" in p.stdout
    tf.apply()
    assert "<sensitive>" in tf.run("output", "-no-color").stdout
    assert tf.outputs()["api_token"] == token, "output -json deliberately reveals it"
    assert token in (tf.cwd / "terraform.tfstate").read_text(), "sensitive is not encryption: state has it"
    mode = stat.S_IMODE((tf.cwd / "out/token.txt").stat().st_mode)
    assert mode == 0o600
    tf.destroy()


def test_validation_rejects_duplicate_users_and_a_short_token(workdir):
    tf = tfkit.TF(workdir(LESSON), env={"TF_VAR_enable_container": "false"})
    tf.init()
    code, text = tf.plan_exit("-var", "api_token=short", "-var", 'users=["alice","alice"]')
    assert code == 1
    assert "users must not contain duplicates" in text
    assert "api_token must be at least 16 characters" in text


def test_dynamic_blocks_publish_ports_and_set_labels_on_a_real_container(workdir):
    need("docker")
    sh(["docker", "image", "inspect", "orders:dev"], timeout=30)
    sh(["docker", "rm", "-f", "orders-staging"], check=False)
    tf = tfkit.TF(workdir(LESSON), env={"TF_VAR_api_token": _token()})
    tf.init()
    try:
        tf.apply("-var", "environment=staging", "-var", 'extra_labels={team="payments",tier="backend"}')
        assert tf.outputs()["container_name"] == "orders-staging"
        info = json.loads(sh(["docker", "inspect", "orders-staging"]).stdout)[0]
        labels = info["Config"]["Labels"]
        assert {k: labels[k] for k in ("app", "environment", "managed-by", "team", "tier")} == {
            "app": "orders", "environment": "staging", "managed-by": "terraform", "team": "payments", "tier": "backend"}
        host_port = sh(["docker", "port", "orders-staging", "8080/tcp"]).stdout.splitlines()[0].rsplit(":", 1)[1]
        _, body = wait_http(f"http://127.0.0.1:{host_port}/version", timeout=60)
        assert json.loads(body)["version"] == "staging"
        assert json.loads(body)["greeting"] == "orders-staging"

        # count = 0 removes the container and nothing else.
        plan = tf.plan_json("-var", "environment=staging", "-var", 'extra_labels={team="payments",tier="backend"}',
                            "-var", "enable_container=false")
        assert tfkit.changed(plan) == {"docker_container.orders[0]": ["delete"]}
    finally:
        tf.destroy("-var", "environment=staging", check=False)
        sh(["docker", "rm", "-f", "orders-staging"], check=False)

