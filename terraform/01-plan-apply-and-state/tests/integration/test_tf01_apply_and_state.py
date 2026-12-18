"""Lesson 01 integration: plan, apply a saved plan, read the state, change one input, lose the state, destroy.

Author: Animesh Kumar Dubey

Runs the real terraform binary with the hashicorp/local and hashicorp/random providers
in a throwaway copy of the lesson. No cloud, no emulator.
"""

import json
import re
import shutil
from pathlib import Path

import tfkit

LESSON = Path(__file__).resolve().parents[2]


def _state(wd: Path) -> dict:
    return json.loads((wd / "terraform.tfstate").read_text())


def test_plan_apply_state_and_destroy(workdir):
    wd = workdir(LESSON)
    tf = tfkit.TF(wd)
    tf.init()

    # 1. A saved plan is exactly what apply will do: three creates, nothing else.
    plan = tf.plan_json()
    assert tfkit.actions(plan) == {"local_file.inventory": ["create"], "random_id.build": ["create"],
                                   "random_pet.server": ["create"]}
    assert not (wd / "terraform.tfstate").exists(), "plan must not write state"
    tf.run("apply", "-input=false", "-no-color", "tfplan")

    # 2. The file is real and agrees with the outputs.
    out = tf.outputs()
    inventory = json.loads((wd / "out" / "inventory.json").read_text())
    assert inventory == {"environment": "dev", "server": out["server_name"], "build": out["build_id"]}
    assert re.fullmatch(r"orders-[a-z]+-[a-z]+", out["server_name"])
    assert re.fullmatch(r"[0-9a-f]{8}", out["build_id"])

    # 3. The state file: format 4, a lineage that never changes, a serial that grows.
    s1 = _state(wd)
    assert s1["version"] == 4
    assert re.fullmatch(r"[0-9a-f-]{36}", s1["lineage"])
    by_addr = {f"{r['type']}.{r['name']}": r for r in s1["resources"]}
    assert sorted(by_addr) == ["local_file.inventory", "random_id.build", "random_pet.server"]
    assert by_addr["random_pet.server"]["instances"][0]["attributes"]["id"] == out["server_name"]
    assert "registry.terraform.io/hashicorp/random" in by_addr["random_pet.server"]["provider"]

    # 4. `terraform show -json` is the supported way to read state; it agrees with the file.
    shown = tf.show_json()
    values = {r["address"]: r["values"] for r in shown["values"]["root_module"]["resources"]}
    assert values["random_id.build"]["hex"] == out["build_id"]
    assert tf.state_list() == sorted(by_addr)

    # 5. Nothing changed, so the next plan is empty (exit code 0).
    code, text = tf.plan_exit()
    assert code == 0, text

    # 6. Changing one input replaces only what depends on it; the random values survive.
    plan = tf.plan_json("-var", "environment=staging")
    assert tfkit.changed(plan) == {"local_file.inventory": ["delete", "create"]}
    tf.run("apply", "-input=false", "-no-color", "tfplan")
    assert json.loads((wd / "out" / "inventory.json").read_text())["server"] == out["server_name"]
    s2 = _state(wd)
    assert s2["lineage"] == s1["lineage"] and s2["serial"] > s1["serial"]
    assert (wd / "terraform.tfstate.backup").exists()

    # 7. State is Terraform's only memory: without it, everything looks new again.
    shutil.move(wd / "terraform.tfstate", wd / "saved.tfstate")
    code, text = tf.plan_exit("-var", "environment=staging")
    assert code == 2 and "3 to add, 0 to change, 0 to destroy" in text, text
    shutil.move(wd / "saved.tfstate", wd / "terraform.tfstate")

    # 8. Destroy removes the file and empties the state, keeping its lineage.
    tf.destroy("-var", "environment=staging")
    assert not (wd / "out" / "inventory.json").exists()
    s3 = _state(wd)
    assert s3["resources"] == [] and s3["lineage"] == s1["lineage"] and s3["serial"] > s2["serial"]


def test_invalid_input_fails_at_plan_time(workdir):
    tf = tfkit.TF(workdir(LESSON))
    tf.init()
    code, text = tf.plan_exit("-var", "environment=qa")
    assert code == 1
    assert "environment must be one of dev, staging, prod." in text


def test_a_stale_saved_plan_is_refused(workdir):
    """A plan records the state serial it was made from; apply refuses it once state moved on."""
    tf = tfkit.TF(workdir(LESSON))
    tf.init()
    tf.apply()
    tf.run("plan", "-input=false", "-no-color", "-out=old.tfplan", "-var", "environment=prod")
    tf.apply("-var", "environment=staging")
    p = tf.run("apply", "-input=false", "-no-color", "old.tfplan", check=False)
    assert p.returncode != 0
    assert "Saved plan is stale" in tfkit.flat(p.stdout + p.stderr)
    tf.destroy("-var", "environment=staging")
