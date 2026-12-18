"""Lesson 04 unit tests: backend settings, lock file, Moto-only credentials, remote state wiring.

Author: Animesh Kumar Dubey
"""

import re
from pathlib import Path

import hclrules

LESSON = Path(__file__).resolve().parents[2]


def _backend(stack: str) -> dict:
    for t in hclrules.merged(LESSON / stack)["terraform"]:
        for b in t.get("backend", []):
            return b["s3"]
    raise AssertionError(f"{stack} has no backend block")


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_network_and_app_use_s3_with_the_native_lock_file_and_distinct_keys():
    keys = set()
    for stack in ("network", "app"):
        b = _backend(stack)
        assert b["use_lockfile"] is True
        assert "dynamodb_table" not in b, "the DynamoDB lock table is deprecated; use_lockfile replaces it"
        assert b["encrypt"] is True and b["use_path_style"] is True
        for flag in ("skip_credentials_validation", "skip_requesting_account_id", "skip_metadata_api_check"):
            assert b[flag] is True
        assert "endpoints" not in b and "access_key" not in b, "endpoint and keys come from -backend-config"
        keys.add(b["key"])
    assert keys == {"network/terraform.tfstate", "app/terraform.tfstate"}


def test_bootstrap_keeps_local_state_and_versions_and_encrypts_the_bucket():
    cfg = hclrules.merged(LESSON / "bootstrap")
    assert not any("backend" in t for t in cfg["terraform"])
    types = {t for t, _, _ in hclrules.resources(cfg)}
    assert {"aws_s3_bucket_versioning", "aws_s3_bucket_server_side_encryption_configuration",
            "aws_s3_bucket_public_access_block"} <= types


def test_tfbackend_points_at_local_moto_with_dummy_credentials_only():
    text = (LESSON / "moto.s3.tfbackend").read_text()
    assert re.search(r'endpoints\s*=\s*\{\s*s3\s*=\s*"http://localhost:5000"\s*\}', text)
    assert re.findall(r'(access_key|secret_key)\s*=\s*"([^"]*)"', text) == [("access_key", "test"), ("secret_key", "test")]


def test_app_reads_network_outputs_by_the_network_key():
    cfg = hclrules.merged(LESSON / "app")
    (_, _, rs), = [r for r in hclrules.resources(cfg, "data") if r[0] == "terraform_remote_state"]
    assert rs["backend"] == "s3"
    assert rs["config"]["key"] == _backend("network")["key"]
    sg = {n: b for t, n, b in hclrules.resources(cfg) if t == "aws_security_group"}["app"]
    assert sg["vpc_id"] == "local.network.vpc_id"


def test_every_provider_targets_the_emulator():
    for stack in ("bootstrap", "network", "app"):
        aws = hclrules.merged(LESSON / stack)["provider"][0]["aws"]
        assert aws["access_key"] == "test" and aws["secret_key"] == "test"
        assert aws["skip_credentials_validation"] is True and aws["s3_use_path_style"] is True
        assert set(aws["endpoints"][0].values()) == {"var.aws_endpoint"}
