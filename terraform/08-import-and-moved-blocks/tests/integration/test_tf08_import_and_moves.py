"""Lesson 08 integration: adopt hand-made objects with import blocks, refactor with moved blocks,
and prove that neither destroys or rewrites anything.

Author: Animesh Kumar Dubey
"""

import uuid
from pathlib import Path

import pytest
from testkit import need, sh

import tfkit

LESSON = Path(__file__).resolve().parents[2]
BUSYBOX = "busybox:1.37.0"



@pytest.fixture
def volumes():
    """Hand-made docker volumes (the "legacy" objects); always removed at the end."""
    need("docker")
    made: list[str] = []

    def make(name: str, content: str) -> str:
        sh(["docker", "volume", "create", name])
        made.append(name)
        sh(["docker", "run", "--rm", "-v", f"{name}:/data", BUSYBOX, "sh", "-c", f"echo {content} > /data/keep.txt"])
        return name

    yield make
    for name in made:
        sh(["docker", "volume", "rm", "-f", name], check=False)


def _read(volume: str) -> str:
    return sh(["docker", "run", "--rm", "-v", f"{volume}:/data:ro", BUSYBOX, "cat", "/data/keep.txt"]).stdout.strip()


def test_import_blocks_adopt_without_creating_or_destroying(workdir, volumes):
    tag = uuid.uuid4().hex[:6]
    legacy = volumes(f"cdt-legacy-{tag}", "legacy-data")
    extra = {"cache": volumes(f"cdt-cache-{tag}", "cache-data"), "logs": volumes(f"cdt-logs-{tag}", "log-data")}
    tf = tfkit.TF(workdir(LESSON / "import"), env={
        "TF_VAR_legacy_volume_name": legacy,
        "TF_VAR_extra_volumes": "{" + ",".join(f'{k}="{v}"' for k, v in extra.items()) + "}",
        "TF_VAR_legacy_shard": "15",
    })
    tf.init()

    plan = tf.plan_json()
    imported = sorted(c["address"] for c in plan["resource_changes"] if c["change"].get("importing"))
    assert imported == ['docker_volume.extra["cache"]', 'docker_volume.extra["logs"]',
                        "docker_volume.legacy", "random_integer.shard"]
    assert tfkit.changed(plan) == {}, "an import with matching configuration is a no-op"
    code, text = tf.plan_exit()
    assert code == 2 and "Plan: 4 to import, 0 to add, 0 to change, 0 to destroy." in text

    tf.run("apply", "-input=false", "-no-color", "tfplan")
    assert tf.outputs()["shard"] == 15
    assert tf.outputs()["extra_volumes"] == extra
    assert _read(legacy) == "legacy-data", "the data inside the adopted volume is untouched"
    code, text = tf.plan_exit()
    assert code == 0 and "No changes." in text, "after the import the import blocks are inert"

    tf.destroy()
    assert sh(["docker", "volume", "inspect", legacy], check=False).returncode != 0, "Terraform now owns it"


def test_generate_config_out_writes_the_resource_block(workdir, volumes):
    name = volumes(f"cdt-generated-{uuid.uuid4().hex[:6]}", "x")
    root = workdir(LESSON / "import", name="generate")
    for f in ("main.tf", "variables.tf", "outputs.tf"):
        (root / f).unlink()
    (root / "generate.tf").write_text(
        f'import {{\n  to = docker_volume.generated\n  id = "{name}"\n}}\n', encoding="utf-8")
    tf = tfkit.TF(root)
    tf.init()
    tf.run("plan", "-input=false", "-no-color", "-generate-config-out=generated.tf")
    generated = (root / "generated.tf").read_text(encoding="utf-8")
    assert 'resource "docker_volume" "generated"' in generated
    assert f'name        = "{name}"' in generated or f'name = "{name}"' in generated
    code, text = tf.plan_exit()
    assert code == 2 and "1 to import, 0 to add, 0 to change, 0 to destroy" in text


def test_moved_blocks_turn_a_rewrite_into_renames(workdir):
    root = workdir(LESSON / "refactor/v1", name="refactor")
    tf = tfkit.TF(root)
    tf.init()
    tf.apply()
    pet = tf.outputs()["pet_name"]
    files = {p.name: p.stat().st_mtime_ns for p in (root / "out").iterdir()}
    assert sorted(files) == ["README.txt", "config-blue.txt", "config-green.txt", "legacy-note.txt"]

    tfkit.swap_config(root, LESSON / "refactor/v2")
    tf.init()

    # Counter-proof: the same v2 code without refactor.tf destroys all 5 objects and creates 4.
    (root / "refactor.tf").rename(root / "refactor.tf.off")
    naive = tfkit.changed(tf.plan_json())
    assert sorted(a for a, act in naive.items() if "delete" in act) == [
        "local_file.config[0]", "local_file.config[1]", "local_file.legacy_note", "local_file.readme",
        "random_pet.name"]
    assert sorted(a for a, act in naive.items() if "create" in act) == [
        'local_file.config["blue"]', 'local_file.config["green"]', "module.docs.local_file.this",
        "random_pet.service_name"]
    (root / "refactor.tf.off").rename(root / "refactor.tf")

    plan = tf.plan_json()
    assert tfkit.changed(plan) == {"local_file.legacy_note": ["forget"]}
    moves = {c["address"]: c["previous_address"] for c in plan["resource_changes"] if c.get("previous_address")}
    assert moves == {
        "random_pet.service_name": "random_pet.name",
        'local_file.config["blue"]': "local_file.config[0]",
        'local_file.config["green"]': "local_file.config[1]",
        "module.docs.local_file.this": "local_file.readme",
    }
    code, text = tf.plan_exit()
    assert "has moved to" in text and "will no longer be managed by Terraform" in text
    assert "0 to destroy" in text

    tf.run("apply", "-input=false", "-no-color", "tfplan")
    assert tf.outputs()["pet_name"] == pet, "random_pet was renamed, not regenerated"
    assert sorted(tf.state_list()) == sorted(
        ['local_file.config["blue"]', 'local_file.config["green"]', "module.docs.local_file.this",
         "random_pet.service_name"])
    assert {p.name: p.stat().st_mtime_ns for p in (root / "out").iterdir()} == files, "no file was rewritten"

    # The moves are now recorded in state: the blocks can go from a root configuration.
    (root / "refactor.tf").unlink()
    code, text = tf.plan_exit()
    assert code == 0 and "No changes." in text
    tf.destroy()
    assert (root / "out/legacy-note.txt").exists(), "forgotten objects survive destroy too"
