"""hclrules beyond the section tests: backend files, provider sources, fmt, file headers and the inventory.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

from pathlib import Path

import pytest

import hclrules

HEADER = "# Author: Animesh Kumar Dubey\n"


def write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


GOOD_ROOT = HEADER + '''terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = { source = "hashicorp/aws", version = "6.20.0" }
  }
}
'''


def test_backend_files_may_only_hold_motos_dummy_credentials(tmp_path):
    write(tmp_path, "main.tf", GOOD_ROOT)
    write(tmp_path, "moto.tfbackend", 'bucket     = "state"\naccess_key = "test"\nsecret_key = "hunter2"\n')
    write(tmp_path, "dev.tfvars", 'owner = "ASIAABCDEFGHIJKLMNOP"\n')
    assert hclrules.violations(tmp_path) == [
        "./dev.tfvars: looks like an AWS access key id",
        './moto.tfbackend: secret_key must be Moto\'s dummy "test"',
    ]


def test_every_required_provider_needs_a_source(tmp_path):
    write(tmp_path, "main.tf", '''terraform {
  required_version = ">= 1.11"
  required_providers {
    local = { version = "2.5.3" }
  }
}
''')
    assert hclrules.violations(tmp_path) == [".: provider local has no source"]


def test_a_module_with_a_floor_and_no_provider_block_passes(tmp_path):
    write(tmp_path, "modules/site/main.tf", '''terraform {
  required_version = ">= 1.11"
  required_providers {
    local = { source = "hashicorp/local", version = ">= 2.5, < 3.0" }
  }
}
resource "local_file" "f" {
  filename = "a"
  content  = "b"
}
''')
    assert hclrules.violations(tmp_path) == []
    assert hclrules.is_module(tmp_path / "modules" / "site") and not hclrules.is_module(tmp_path)


def test_a_checkout_below_a_folder_called_modules_does_not_turn_roots_into_modules(tmp_path):
    lesson = tmp_path / "modules" / "cloud-devops-tutorials" / "terraform" / "01"
    write(lesson, "main.tf", GOOD_ROOT)
    assert hclrules.violations(lesson) == []


def test_config_dirs_skip_state_tests_and_docs(tmp_path):
    for rel in ("a/main.tf", "b/c/x.tofu", ".terraform/modules/m/main.tf", "tests/fixtures/main.tf",
                "docs/example.tf", "out/plan.tf"):
        write(tmp_path, rel, "")
    assert hclrules.config_dirs(tmp_path) == [tmp_path / "a", tmp_path / "b" / "c"]


def test_fmt_clean_runs_terraform_fmt_recursively(tools, tmp_path):
    hclrules.assert_fmt_clean(tmp_path)
    (call,) = tools.calls()
    assert call["args"] == ["fmt", "-check", "-recursive", "-diff", str(tmp_path)]
    assert call["env"]["PWD"] == str(tmp_path)
    tools.answer("terraform-fmt--check", "main.tf\n--- old/main.tf\n", rc=3)
    with pytest.raises(AssertionError, match="terraform fmt would change:\nmain.tf\n--- old/main.tf"):
        hclrules.assert_fmt_clean(tmp_path)


def test_headers_ok_lists_files_without_an_author_line(tmp_path):
    write(tmp_path, "main.tf", GOOD_ROOT)
    write(tmp_path, "dev.tfvars", 'env = "dev"\n')                          # missing
    write(tmp_path, "Makefile", "\n" * 3 + "# Author: Animesh Kumar Dubey\nall:\n")  # within 12 lines
    write(tmp_path, "policy/deny.rego", "package main\n" + "\n" * 12 + HEADER)  # too far down
    write(tmp_path, "tests/unit/test_x.py", "def test(): pass\n")             # tests are checked
    write(tmp_path, "tests/regression/golden/plan.yaml", "a: 1\n")            # goldens are not
    write(tmp_path, "tests/__init__.py", "")
    write(tmp_path, ".terraform/modules/m/main.tf", "")                       # downloaded code is not
    write(tmp_path, "out/x.yml", "")
    assert hclrules.headers_ok(tmp_path) == ["dev.tfvars", "policy/deny.rego", "tests/unit/test_x.py"]


def test_assert_lesson_rules_lists_every_problem(tmp_path):
    write(tmp_path, "main.tf", 'variable "v" {\n  description = "v"\n}\noutput "o" {\n  value = 1\n}\n')
    hclrules.assert_lesson_rules(tmp_path / "nothing-here")
    with pytest.raises(AssertionError) as e:
        hclrules.assert_lesson_rules(tmp_path)
    assert str(e.value).splitlines() == [".: no required_version", ".: variable v has no type",
                                         ".: variable v has no validation block", ".: output o has no description"]


def test_inventory_summarises_each_configuration(tmp_path):
    write(tmp_path, "main.tf", GOOD_ROOT + '''
variable "names" {
  description = "names"
  type        = set(string)
  validation {
    condition     = length(var.names) > 0
    error_message = "at least one"
  }
}
variable "token" {
  description = "token"
  type        = string
  sensitive   = true
  validation {
    condition     = length(var.token) > 3
    error_message = "short"
  }
}
resource "aws_s3_bucket" "b" {
  for_each = var.names
  bucket   = each.key
  lifecycle {
    prevent_destroy       = true
    create_before_destroy = true
  }
}
resource "aws_s3_bucket" "one" {
  count  = 1
  bucket = "one"
}
data "aws_caller_identity" "me" {}
ephemeral "random_password" "p" {
  length = 8
}
module "site" {
  source = "./modules/site"
}
moved {
  from = aws_s3_bucket.old
  to   = aws_s3_bucket.one
}
import {
  to = aws_s3_bucket.one[0]
  id = "one"
}
output "arn" {
  description = "arn"
  value       = aws_s3_bucket.one[0].arn
}
''')
    inv = hclrules.inventory(tmp_path)
    assert inv == {".": {
        "providers": {"aws": "hashicorp/aws 6.20.0"},
        "resources": ["aws_s3_bucket.b [for_each] lifecycle=['create_before_destroy', 'prevent_destroy']",
                      "aws_s3_bucket.one [count]", "data.aws_caller_identity.me", "ephemeral.random_password.p"],
        "modules": ["site <- ./modules/site"],
        "variables": ["names: set(string)", "token: string (sensitive)"],
        "outputs": ["arn"],
        "moved": 1,
        "import": 1,
    }}
