"""Lesson 08 unit tests: every v1 address has a destination in v2, every import has a target.

Author: Animesh Kumar Dubey
"""

import shutil
from pathlib import Path

from testkit import need, sh

import hclrules

LESSON = Path(__file__).resolve().parents[2]
V1 = hclrules.merged(LESSON / "refactor/v1")
V2 = hclrules.merged(LESSON / "refactor/v2")
IMPORT = hclrules.merged(LESSON / "import")
DEFAULT_COLOURS = ["blue", "green"]


def _v1_addresses() -> set[str]:
    out = set()
    for t, n, body in hclrules.resources(V1):
        if "count" in body:
            out |= {f"{t}.{n}[{i}]" for i in range(len(DEFAULT_COLOURS))}
        else:
            out.add(f"{t}.{n}")
    return out


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_every_v1_address_is_moved_or_removed_in_v2():
    moved = {m["from"]: m["to"] for m in V2["moved"]}
    removed = {r["from"] for r in V2["removed"]}
    assert _v1_addresses() == set(moved) | removed
    assert not set(moved) & removed


def test_count_positions_map_to_the_keys_of_the_default_colours():
    v1_default = dict(hclrules.labelled(V1["variable"]))["colours"]["default"]
    assert v1_default == DEFAULT_COLOURS
    moved = {m["from"]: m["to"] for m in V2["moved"]}
    for i, colour in enumerate(DEFAULT_COLOURS):
        assert moved[f"local_file.config[{i}]"] == f'local_file.config["{colour}"]'


def test_removed_block_keeps_the_object():
    (removed,) = V2["removed"]
    assert removed["lifecycle"] == [{"destroy": False}]


def test_v1_and_v2_write_the_same_files():
    """Same filename and content expressions, so the move never rewrites a file."""
    v1 = {f"{t}.{n}": b for t, n, b in hclrules.resources(V1)}
    v2 = {f"{t}.{n}": b for t, n, b in hclrules.resources(V2)}
    assert v1["local_file.config"]["content"].replace("var.colours[count.index]", "X") == \
        v2["local_file.config"]["content"].replace("each.key", "X")
    module = dict(hclrules.labelled(V2["module"]))["docs"]
    assert module["filename"] == v1["local_file.readme"]["filename"]
    readme = hclrules.merged(LESSON / "refactor/v2/modules/readme")
    assert dict((f"{t}.{n}", b) for t, n, b in hclrules.resources(readme))["local_file.this"]["content"] == \
        v1["local_file.readme"]["content"]


def test_every_import_block_targets_a_declared_resource():
    declared = {f"{t}.{n}" for t, n, _ in hclrules.resources(IMPORT)}
    targets = {i["to"].split("[")[0] for i in IMPORT["import"]}
    assert targets == declared


def test_random_integer_import_id_matches_its_bounds():
    shard = {f"{t}.{n}": b for t, n, b in hclrules.resources(IMPORT)}["random_integer.shard"]
    (imp,) = [i for i in IMPORT["import"] if i["to"] == "random_integer.shard"]
    assert imp["id"].endswith(f",{shard['min']},{shard['max']}")


# Like terraform, it refuses to generate into a file that already exists.
STAND_IN_TERRAFORM = """#!/bin/sh
if [ "$1" = plan ]; then
  if [ -e generated.tf ]; then echo "Error: Target generated file already exists" >&2; exit 1; fi
  echo "# generated" > generated.tf
fi
"""


def test_make_generate_can_run_twice(tmp_path):
    need("make")
    lesson = tmp_path / "lesson"
    (lesson / "import").mkdir(parents=True)
    shutil.copy(LESSON / "Makefile", lesson)
    shutil.copy(LESSON / "import/versions.tf", lesson / "import")
    terraform = tmp_path / "terraform"
    terraform.write_text(STAND_IN_TERRAFORM)
    terraform.chmod(0o755)
    for _ in range(2):
        sh(["make", "-C", str(lesson), "generate", f"TF={terraform}"], timeout=60)
    assert sorted(f.name for f in (lesson / ".work/generate").iterdir()) == ["generate.tf", "generated.tf", "versions.tf"]
