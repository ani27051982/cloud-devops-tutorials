"""Lesson 05 integration: one state per environment, two ways, and the guard against the wrong tfvars.

Author: Animesh Kumar Dubey
"""

import json
from pathlib import Path

import tfkit

LESSON = Path(__file__).resolve().parents[2]


def _summary(path: Path) -> dict:
    return json.loads(path.read_text())


def test_directory_per_environment_keeps_separate_states(workdir):
    root = workdir(LESSON)
    dev, prod = tfkit.TF(root / "dir-per-env/envs/dev"), tfkit.TF(root / "dir-per-env/envs/prod")
    for tf in (dev, prod):
        tf.init()
        tf.apply()
    assert len(dev.outputs()["instance_names"]) == 1
    assert len(prod.outputs()["instance_names"]) == 3
    assert _summary(prod.cwd / "out/prod/summary.json") == {
        "environment": "prod", "replicas": 3, "instance_size": "large", "log_level": "warn"}
    assert (prod.cwd / "out/prod/RUNBOOK.txt").exists() and not (dev.cwd / "out/prod").exists()
    assert (dev.cwd / "terraform.tfstate").exists() and (prod.cwd / "terraform.tfstate").exists()

    # Destroying dev cannot touch prod: it is another folder, another state.
    prod_state = (prod.cwd / "terraform.tfstate").read_text()
    dev.destroy()
    assert (prod.cwd / "terraform.tfstate").read_text() == prod_state
    code, _ = prod.plan_exit()
    assert code == 0


def test_prod_rules_hold_in_the_folder_layout(workdir):
    root = workdir(LESSON)
    main = root / "dir-per-env/envs/prod/main.tf"
    main.write_text(main.read_text().replace('log_level     = "warn"', 'log_level     = "debug"')
                    .replace("replicas      = 3", "replicas      = 1"))
    tf = tfkit.TF(root / "dir-per-env/envs/prod")
    tf.init()
    code, text = tf.plan_exit()
    assert code == 1
    assert "prod needs at least 2 replicas." in text
    assert "debug logging is not allowed in prod." in text


def test_workspaces_keep_one_state_each_and_refuse_the_wrong_tfvars(workdir):
    root = workdir(LESSON)
    tf = tfkit.TF(root / "workspaces")
    tf.init()

    # The default workspace is not an environment.
    code, text = tf.plan_exit("-var-file=env/dev.tfvars")
    assert code == 1 and 'Workspace "default" does not match environment "dev"' in text

    for env in ("dev", "prod"):
        tf.run("workspace", "new", env)
        tf.apply(f"-var-file=env/{env}.tfvars")
        assert tf.outputs()["workspace"] == env
    assert tf.run("workspace", "show").stdout.strip() == "prod"
    assert (tf.cwd / "terraform.tfstate.d/dev/terraform.tfstate").exists()
    assert (tf.cwd / "terraform.tfstate.d/prod/terraform.tfstate").exists()
    assert len(tf.outputs()["instance_names"]) == 3

    # The accident the guard exists for: prod workspace, dev values.
    code, text = tf.plan_exit("-var-file=env/dev.tfvars")
    assert code == 1 and 'Workspace "prod" does not match environment "dev"' in text

    tf.run("workspace", "select", "dev")
    code, _ = tf.plan_exit("-var-file=env/dev.tfvars")
    assert code == 0
    assert len(tf.outputs()["instance_names"]) == 1
    for env in ("dev", "prod"):
        tf.run("workspace", "select", env)
        tf.destroy(f"-var-file=env/{env}.tfvars")


def test_the_guard_also_stops_a_destroy_with_the_wrong_tfvars(tmp_path):
    """Preconditions are not evaluated by a destroy, so var.environment carries the same rule.

    Built from the lesson's own guard and variables, with one built-in resource in place of the
    module: no provider to download, so this runs without the registry as well.
    """
    for f in ("variables.tf", "env/dev.tfvars", "env/prod.tfvars"):
        (tmp_path / f).parent.mkdir(exist_ok=True)
        (tmp_path / f).write_text((LESSON / "workspaces" / f).read_text())
    guard = (LESSON / "workspaces/main.tf").read_text().split('module "service"')[0]
    (tmp_path / "main.tf").write_text(
        guard + 'resource "terraform_data" "service" {\n  count = var.replicas\n  input = var.log_level\n}\n')
    tf = tfkit.TF(tmp_path)
    tf.run("init", "-input=false", "-no-color")
    tf.run("workspace", "new", "prod")
    tf.apply("-var-file=env/prod.tfvars")
    before = tf.state_list()
    assert len(before) == 4
    refused = tf.destroy("-var-file=env/dev.tfvars", check=False)
    assert tf.state_list() == before, "prod was destroyed with dev's tfvars"
    assert refused.returncode == 1
    assert 'Workspace "prod" does not match environment "dev"' in tfkit.flat(refused.stdout + refused.stderr)
    tf.destroy("-var-file=env/prod.tfvars")
    assert tf.state_list() == []
