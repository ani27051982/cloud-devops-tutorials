"""Lesson 05 unit tests: both layouts follow the rules, agree on pins and values, and guard prod.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import hcl2
import hclrules

LESSON = Path(__file__).resolve().parents[2]
ENVS = LESSON / "dir-per-env/envs"
WS = LESSON / "workspaces"


def _tfvars(env: str) -> dict:
    with open(WS / "env" / f"{env}.tfvars") as f:
        return hclrules._clean(hcl2.load(f))


def _module_args(env: str) -> dict:
    return dict(hclrules.labelled(hclrules.merged(ENVS / env)["module"]))["service"]


def test_terraform_fmt_is_clean():
    hclrules.assert_fmt_clean(LESSON)


def test_section_rules():
    hclrules.assert_lesson_rules(LESSON)


def test_every_file_has_the_author_header():
    assert hclrules.headers_ok(LESSON) == []


def test_every_environment_pins_the_same_versions():
    pins = {str(d.relative_to(LESSON)): hclrules.required_providers(hclrules.merged(d))
            for d in (ENVS / "dev", ENVS / "prod", WS)}
    assert len({repr(sorted(p.items())) for p in pins.values()}) == 1, pins


def test_both_layouts_use_the_same_module():
    assert _module_args("dev")["source"] == _module_args("prod")["source"] == "../../modules/service"
    ws_module = dict(hclrules.labelled(hclrules.merged(WS)["module"]))["service"]
    assert (WS / ws_module["source"]).resolve() == (LESSON / "dir-per-env/modules/service").resolve()


def test_tfvars_set_every_workspace_variable_and_match_the_env_folders():
    declared = {n for n, _ in hclrules.labelled(hclrules.merged(WS)["variable"])}
    for env in ("dev", "prod"):
        values = _tfvars(env)
        assert set(values) == declared
        assert values["environment"] == env
        folder = {k: v for k, v in _module_args(env).items() if k in declared}
        assert folder == values, f"{env}: dir-per-env and workspaces disagree"


def test_prod_values_satisfy_the_prod_rules():
    for values in (_tfvars("prod"), _module_args("prod")):
        assert values["replicas"] >= 2
        assert values["log_level"] != "debug"


def test_workspace_guard_compares_workspace_with_tfvars():
    guard = {n: b for t, n, b in hclrules.resources(hclrules.merged(WS)) if t == "terraform_data"}["workspace_guard"]
    pre = guard["lifecycle"][0]["precondition"][0]
    assert pre["condition"] == "terraform.workspace == var.environment"
    validations = dict(hclrules.labelled(hclrules.merged(WS)["variable"]))["environment"]["validation"]
    assert "var.environment == terraform.workspace" in [v["condition"] for v in validations]


def test_module_has_cross_variable_validation_for_prod():
    v = dict(hclrules.labelled(hclrules.merged(LESSON / "dir-per-env/modules/service")["variable"]))
    conditions = [x["condition"] for x in v["replicas"]["validation"] + v["log_level"]["validation"]]
    assert 'var.environment != "prod" || var.replicas >= 2' in conditions
