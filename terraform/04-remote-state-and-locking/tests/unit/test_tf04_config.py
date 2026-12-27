"""Lesson 04 unit tests: backend settings, lock file, Moto-only credentials, remote state wiring.

Author: Animesh Kumar Dubey
"""

import re
import shutil
from pathlib import Path

from testkit import need, sh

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


# The stand-ins wait for each other's line in $LOG instead of for a fixed time, so a slow machine
# cannot change the order; only a make that does not wait misses the last line.
STAND_IN_TERRAFORM = """#!/bin/sh
exec >/dev/null 2>&1  # or the test would wait for this process, not for make
echo "start $*" >> "$LOG"
case "$*" in *-lock-timeout=0s*) exit 1;; esac
i=0; until grep -q "lock-timeout=0s" "$LOG" || [ $((i += 1)) -gt 300 ]; do /bin/sleep 0.1; done
/bin/sleep 0.5
echo "done $*" >> "$LOG"
"""

STAND_IN_SLEEP = """#!/bin/sh
i=0; until grep -q start "$LOG" || [ $((i += 1)) -gt 300 ]; do /bin/sleep 0.1; done
"""


def test_lock_demo_waits_for_the_first_apply_and_runs_its_slow_step_every_time(tmp_path):
    """Without the wait, `make destroy` right after the demo meets the first apply's lock."""
    need("make")
    lesson, bin_dir, log = tmp_path / "lesson", tmp_path / "bin", tmp_path / "log"
    (lesson / "app").mkdir(parents=True)
    bin_dir.mkdir()
    shutil.copy(LESSON / "Makefile", lesson)
    for name, script in (("terraform", STAND_IN_TERRAFORM), ("sleep", STAND_IN_SLEEP)):
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)
    sh(["make", "-C", str(lesson), "lock-demo", f"TF={bin_dir / 'terraform'}"], timeout=60,
       env={"PATH": f"{bin_dir}:/usr/bin:/bin", "LOG": str(log)})
    first, second, *rest = log.read_text().splitlines()
    assert first.startswith("start apply") and "-replace=terraform_data.slow_step" in first
    assert second.startswith("start apply") and "-lock-timeout=0s" in second
    assert rest == [first.replace("start", "done", 1)], "make returned while the first apply was still running"
