"""Lesson 01 unit tests: formatting, the section's HCL rules and what this lesson's config promises.

Author: Animesh Kumar Dubey

Offline: python-hcl2 and `terraform fmt` only (no providers, no registry).
"""

from pathlib import Path

import hclrules

LESSON = Path(__file__).resolve().parents[2]


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules_pins_descriptions_validation_no_credentials():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_three_resources_and_the_file_depends_on_both_random_values():
    cfg = hclrules.merged(LESSON)
    found = {f"{t}.{n}": body for t, n, body in hclrules.resources(cfg)}
    assert sorted(found) == ["local_file.inventory", "random_id.build", "random_pet.server"]
    content = found["local_file.inventory"]["content"]
    assert "random_pet.server.id" in content and "random_id.build.hex" in content
    assert found["local_file.inventory"]["file_permission"] == "0644"


def test_environment_validation_lists_the_allowed_values():
    variables = dict(hclrules.labelled(hclrules.merged(LESSON)["variable"]))
    cond = variables["environment"]["validation"][0]["condition"]
    for env in ("dev", "staging", "prod"):
        assert env in cond


def test_state_files_are_never_committed():
    """State holds every value in clear text; the repository ignores it."""
    gitignore = (LESSON.parents[1] / ".gitignore").read_text()
    for pattern in ("*.tfstate", "*.tfstate.*", ".terraform/"):
        assert pattern in gitignore
    assert not list(LESSON.rglob("*.tfstate"))
