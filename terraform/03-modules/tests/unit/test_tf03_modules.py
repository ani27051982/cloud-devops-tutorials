"""Lesson 03 unit tests: module structure, versioning by path, and how the root composes them.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import hclrules

LESSON = Path(__file__).resolve().parents[2]
ROOT_CFG = hclrules.merged(LESSON)
MODULES = dict(hclrules.labelled(ROOT_CFG["module"]))


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules_root_pins_exactly_modules_declare_floors():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_modules_configure_no_providers_and_declare_no_backend():
    for d in hclrules.config_dirs(LESSON / "modules"):
        cfg = hclrules.merged(d)
        assert "provider" not in cfg, d
        assert not any("backend" in t for t in cfg.get("terraform", [])), d


def test_static_site_v2_is_used_twice_and_v1_once():
    sources = {name: body["source"] for name, body in MODULES.items()}
    assert sources == {"name": "./modules/naming/v1", "blog": "./modules/static-site/v2",
                       "docs": "./modules/static-site/v2", "wiki": "./modules/static-site/v1"}
    assert all("version" not in body for body in MODULES.values()), "path sources cannot take a version argument"


def test_naming_module_is_composed_into_every_site():
    assert MODULES["name"]["for_each"] == 'toset(["blog", "docs", "wiki"])'
    for site in ("blog", "docs", "wiki"):
        assert MODULES[site]["site_name"] == f'module.name["{site}"].name'


def test_v2_keeps_every_v1_output_and_adds_index_path():
    v1 = {n for n, _ in hclrules.labelled(hclrules.merged(LESSON / "modules/static-site/v1")["output"])}
    v2 = {n for n, _ in hclrules.labelled(hclrules.merged(LESSON / "modules/static-site/v2")["output"])}
    assert v1 < v2 and v2 - v1 == {"index_path"}


def test_v2_changes_the_pages_type_and_the_changelog_says_so():
    v1 = dict(hclrules.labelled(hclrules.merged(LESSON / "modules/static-site/v1")["variable"]))
    v2 = dict(hclrules.labelled(hclrules.merged(LESSON / "modules/static-site/v2")["variable"]))
    assert v1["pages"]["type"] == "map(string)"
    assert "object(" in v2["pages"]["type"]
    changelog = (LESSON / "modules/static-site/CHANGELOG.md").read_text()
    assert "## v2 (breaking)" in changelog and "map(object(" in changelog


def test_module_resources_keep_the_same_addresses_across_versions():
    """Same addresses in v1 and v2 mean an upgrade needs no moved blocks and random_id (the site_id) survives."""
    def addrs(v):
        return {f"{t}.{n}" for t, n, _ in hclrules.resources(hclrules.merged(LESSON / f"modules/static-site/{v}"))}
    assert addrs("v1") <= addrs("v2")
