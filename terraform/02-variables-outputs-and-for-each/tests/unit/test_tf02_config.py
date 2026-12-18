"""Lesson 02 unit tests: formatting, section rules, and the shapes this lesson teaches.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import hclrules

LESSON = Path(__file__).resolve().parents[2]
CFG = hclrules.merged(LESSON)
RES = {f"{t}.{n}": b for t, n, b in hclrules.resources(CFG)}
VARS = dict(hclrules.labelled(CFG["variable"]))
OUTS = dict(hclrules.labelled(CFG["output"]))


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_count_addresses_by_position_and_for_each_by_key():
    assert RES["local_file.by_count"]["count"] == "length(var.users)"
    assert "count.index" in RES["local_file.by_count"]["filename"]
    assert RES["local_file.by_each"]["for_each"] == "local.users_by_name"
    assert "each.key" in RES["local_file.by_each"]["filename"]


def test_for_each_keys_are_unique_by_validation():
    conditions = [v["condition"] for v in VARS["users"]["validation"]]
    assert any("distinct(var.users)" in c for c in conditions)


def test_sensitive_input_has_no_default_and_its_output_is_sensitive():
    assert VARS["api_token"]["sensitive"] is True
    assert "default" not in VARS["api_token"]
    assert OUTS["api_token"]["sensitive"] is True
    assert RES["local_sensitive_file.token"]["file_permission"] == "0600"


def test_dynamic_blocks_generate_ports_and_labels():
    dyn = {name: body for block in RES["docker_container.orders"]["dynamic"] for name, body in block.items()}
    assert dyn["ports"]["for_each"] == "var.container_ports"
    assert dyn["labels"]["for_each"] == "local.common_labels"
    assert RES["docker_container.orders"]["count"] == "var.enable_container ? 1 : 0"


def test_optional_object_attribute_for_external_port():
    assert "optional(number)" in VARS["container_ports"]["type"]
