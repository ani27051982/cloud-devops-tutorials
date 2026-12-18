"""Lesson 10 unit tests: one configuration for two tools, with OpenTofu-only settings kept in *.tofu.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

from testkit import need, sh

import hclrules

LESSON = Path(__file__).resolve().parents[2]
ENC = hclrules.load(LESSON / "encryption.tofu")


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_tofu_fmt_is_clean():
    """`terraform fmt` skips *.tofu files; only `tofu fmt` checks them."""
    need("tofu")
    p = sh(["tofu", "fmt", "-check", "-recursive", "-diff", str(LESSON)], check=False, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_terraform_visible_files_never_mention_opentofu_only_settings():
    for f in LESSON.glob("*.tf"):
        text = f.read_text(encoding="utf-8")
        assert "encryption" not in hclrules.load(f).get("terraform", [{}])[0], f.name
        assert "state_passphrase" not in text, f.name


def test_state_and_plan_encryption_are_enforced():
    (enc,) = ENC["terraform"][0]["encryption"]
    assert enc["state"] == [{"method": "method.aes_gcm.main", "enforced": True}]
    assert enc["plan"] == [{"method": "method.aes_gcm.main", "enforced": True}]
    assert enc["method"] == [{"aes_gcm": {"main": {"keys": "key_provider.pbkdf2.main"}}}]


def test_passphrase_comes_from_a_sensitive_variable_with_no_default():
    (enc,) = ENC["terraform"][0]["encryption"]
    assert enc["key_provider"] == [{"pbkdf2": {"main": {"passphrase": "var.state_passphrase"}}}]
    (var,) = [v["state_passphrase"] for v in ENC["variable"]]
    assert var["sensitive"] is True and "default" not in var
    assert ">= 16" in var["validation"][0]["condition"], "PBKDF2 in OpenTofu needs at least 16 characters"
