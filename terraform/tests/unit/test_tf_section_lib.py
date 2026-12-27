"""Section unit tests: the shared helpers in terraform/_lib behave as the lessons rely on.

Author: Animesh Kumar Dubey

The golden files of every lesson depend on ``normalise_plan`` and the unit tests on
``hclrules``; a bug in either would pass silently, so both are tested on hand-made input.
"""

from pathlib import Path

import pytest

import hclrules
import tfkit

SECTION = Path(__file__).resolve().parents[2]

PLAN = {
    "format_version": "1.2", "terraform_version": "1.17.3", "timestamp": "2026-12-18T00:00:00Z",
    "variables": {"env": {"value": "dev"}, "token": {"value": "s3cret"}, "ports": {"value": [{"internal": 80}]}},
    "configuration": {"root_module": {
        "variables": {"env": {}, "token": {"sensitive": True}, "ports": {}},
        "resources": [{"mode": "managed", "type": "local_file", "name": "f",
                       "expressions": {"filename": {}, "content": {}, "nested": {}}}],
        "module_calls": {"site": {"module": {"resources": [
            {"mode": "managed", "type": "random_id", "name": "r", "expressions": {"byte_length": {}}}]}}}}},
    "resource_changes": [
        {"address": "module.site.random_id.r", "module_address": "module.site", "mode": "managed",
         "type": "random_id", "name": "r",
         "change": {"actions": ["create"], "after": {"byte_length": 2, "hex": None}, "after_unknown": {"hex": True}}},
        {"address": "local_file.f", "mode": "managed", "type": "local_file", "name": "f",
         "action_reason": "replace_because_cannot_update", "previous_address": "local_file.old",
         "change": {"actions": ["delete", "create"],
                    "after": {"filename": "./a", "content": "x", "nested": [{"a": 1}], "file_permission": "0777"},
                    "after_unknown": {}, "after_sensitive": {"content": True}}},
    ],
    "output_changes": {"p": {"actions": ["create"], "after": "./a", "after_unknown": False},
                       "q": {"actions": ["create"], "after_unknown": True},
                       "s": {"actions": ["create"], "after": "x", "after_sensitive": True}},
}


def test_normalise_plan_keeps_configured_known_values_and_drops_the_rest():
    n = tfkit.normalise_plan(PLAN)
    assert n == {
        "resource_changes": [
            {"address": "local_file.f", "actions": ["delete", "create"], "previous_address": "local_file.old",
             "reason": "replace_because_cannot_update", "after": {"content": "(sensitive)", "filename": "./a"}},
            {"address": "module.site.random_id.r", "actions": ["create"], "after": {"byte_length": 2}},
        ],
        "output_changes": {"p": {"actions": ["create"], "value": "./a"},
                           "q": {"actions": ["create"], "value": "(known after apply)"},
                           "s": {"actions": ["create"], "value": "(sensitive)"}},
        "variables": {"env": "dev", "token": "(sensitive)"},
    }


def test_a_list_is_redacted_only_when_one_of_its_elements_is_sensitive():
    """Terraform marks a list element by element: [false, false] means nothing in it is sensitive."""
    change = {"address": "terraform_data.d", "mode": "managed", "type": "terraform_data", "name": "d"}
    config = {"root_module": {"resources": [{"mode": "managed", "type": "terraform_data", "name": "d",
                                             "expressions": {"input": {}}}]}}

    def after(marks):
        plan = {"configuration": config, "resource_changes": [
            {**change, "change": {"actions": ["create"], "after": {"input": ["a", "b"]}, "after_unknown": {},
                                  "after_sensitive": {"input": marks}}}]}
        return tfkit.normalise_plan(plan)["resource_changes"][0]["after"]["input"]

    assert after([False, False]) == ["a", "b"]
    assert after([False, True]) == "(sensitive)"
    assert after({"password": True}) == after(True) == "(sensitive)"


def test_actions_and_changed():
    assert tfkit.changed(PLAN) == {"module.site.random_id.r": ["create"], "local_file.f": ["delete", "create"]}


def _write(tmp_path: Path, rel: str, text: str) -> None:
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_rules_catch_every_kind_of_violation(tmp_path):
    _write(tmp_path, "root/main.tf", '''
terraform {
  required_providers {
    local = { source = "hashicorp/local", version = "~> 2.5" }
  }
}
provider "aws" {
  access_key = "AKIAABCDEFGHIJKLMNOP"
  secret_key = "real-looking-secret"
}
variable "x" { type = string }
variable "flag" {
  description = "ok"
  type        = bool
}
output "o" { value = 1 }
resource "random_id" "r" { byte_length = 2 }
''')
    _write(tmp_path, "modules/m/main.tf", '''
terraform {
  required_version = ">= 1.11"
  required_providers {
    local = { source = "hashicorp/local", version = "2.5.3" }
  }
}
provider "local" {}
''')
    problems = "\n".join(hclrules.violations(tmp_path))
    for expected in ("root: no required_version",
                     "provider random is used but not in required_providers",
                     "provider aws is used but not in required_providers",
                     "root provider local must be pinned exactly",
                     "looks like an AWS access key id",
                     "secret_key is a literal secret",
                     "variable x has no description",
                     "variable x has no validation block",
                     "output o has no description",
                     "module provider local should declare a floor",
                     "a reusable module must not configure provider blocks"):
        assert expected in problems, expected
    assert "variable flag" not in problems, "booleans need no validation"


def test_moto_dummy_credentials_and_expressions_are_allowed(tmp_path):
    _write(tmp_path, "main.tf", '''
terraform {
  required_version = ">= 1.11"
}
variable "t" {
  description = "t"
  type        = string
  sensitive   = true
  validation {
    condition     = length(var.t) > 3
    error_message = "short"
  }
}
locals {
  access_key = "test"
  token      = var.t
}
''')
    assert hclrules.violations(tmp_path) == []


def test_deliberately_bad_folders_are_exempt_from_style_rules_but_not_from_the_key_scan(tmp_path):
    _write(tmp_path, "bad/main.tf", 'variable "x" {}\nlocals {\n  k = "AKIAABCDEFGHIJKLMNOP"\n}\n')
    problems = hclrules.violations(tmp_path, deliberately_bad=("bad",))
    assert len(problems) == 1 and "AWS access key id" in problems[0]


def test_fmt_check_reports_unformatted_files(tmp_path):
    _write(tmp_path, "main.tf", 'locals {\n  a=1\n    bb = 2\n}\n')
    with pytest.raises(AssertionError, match="terraform fmt would change"):
        hclrules.assert_fmt_clean(tmp_path)


def test_the_section_shares_one_terraform_version_everywhere():
    """README, helper and workflow agree on Terraform 1.17.3 and OpenTofu's pinned release."""
    workflow = (SECTION.parent / ".github/workflows/terraform.yml").read_text()
    assert f'terraform_version: "{tfkit.TERRAFORM_VERSION}"' in workflow
    assert f"tofu_{tfkit.TOFU_VERSION}_linux_amd64" in workflow
    assert tfkit.TERRAFORM_VERSION in (SECTION / "README.md").read_text()
