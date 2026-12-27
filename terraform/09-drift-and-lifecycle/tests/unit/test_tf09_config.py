"""Lesson 09 unit tests: each lifecycle rule is where the lesson says it is, and nothing else has one.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import hclrules

LESSON = Path(__file__).resolve().parents[2]
CFG = hclrules.merged(LESSON)
RES = {f"{t}.{n}": b for t, n, b in hclrules.resources(CFG)}


def _lifecycle(address: str) -> dict:
    (block,) = RES[address].get("lifecycle", [{}])
    return block


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_lifecycle_rules_by_resource():
    assert _lifecycle("docker_volume.data") == {"prevent_destroy": True}
    assert _lifecycle("docker_container.orders") == {
        "create_before_destroy": True,
        "replace_triggered_by": ["terraform_data.config_version"],
    }
    assert _lifecycle("local_file.motd") == {"ignore_changes": ["content"]}
    assert _lifecycle("local_file.rendered_config") == {}
    assert _lifecycle("terraform_data.config_version") == {}


def test_create_before_destroy_needs_no_fixed_host_port_and_a_versioned_name():
    """Two containers run side by side during the swap: names and host ports must not clash."""
    (ports,) = RES["docker_container.orders"]["ports"]
    assert "external" not in ports
    assert "app_version" in CFG["locals"][0]["container_name"]
    assert RES["docker_container.orders"]["name"] == "local.container_name"


def test_config_version_is_in_the_name_and_the_trigger_but_not_in_the_env():
    """The name has to change with it: old and new exist together, and Docker names are unique."""
    assert "config_version" in CFG["locals"][0]["container_name"]
    assert "config_version" not in str(RES["docker_container.orders"]["env"])
