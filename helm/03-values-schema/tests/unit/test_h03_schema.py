"""Unit tests for the values-schema lesson: good values render, bad values fail lint and template with clear messages.

Author: Animesh Kumar Dubey

Each file in cases/bad/ names the error it must produce in `# expect:` comment
lines; the test checks that helm lint and helm template both fail and print it.
"""

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

import helmkit

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"
SCHEMA = json.loads((CHART / "values.schema.json").read_text())
GOOD = sorted((LESSON / "cases" / "good").glob("*.yaml"))
BAD = sorted((LESSON / "cases" / "bad").glob("*.yaml"))


def expectations(case: Path) -> list[str]:
    return re.findall(r"^# expect: (.+)$", case.read_text(), flags=re.M)


def test_schema_is_draft_2020_12_and_closed():
    assert SCHEMA["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "Author: Animesh Kumar Dubey" in SCHEMA["$comment"]
    assert SCHEMA["additionalProperties"] is False


def test_every_default_value_is_described_by_the_schema():
    def walk(values: dict, schema: dict, path: str):
        props = schema.get("properties", {})
        for key, value in values.items():
            assert key in props, f"{path}{key} is in values.yaml but not in the schema"
            sub = props[key]
            if "$ref" in sub:
                sub = SCHEMA["$defs"][sub["$ref"].rsplit("/", 1)[1]]
            if isinstance(value, dict):
                walk(value, sub, f"{path}{key}.")

    walk(yaml.safe_load((CHART / "values.yaml").read_text()), SCHEMA, "")


def test_every_value_a_template_reads_is_in_the_schema():
    used = set()
    for tpl in (CHART / "templates").glob("*"):
        used |= set(re.findall(r"\.Values\.([A-Za-z0-9_.]+)", tpl.read_text()))
    for ref in sorted(used):
        node = SCHEMA
        for part in ref.split("."):
            node = node["properties"][part]
            node = SCHEMA["$defs"][node["$ref"].rsplit("/", 1)[1]] if "$ref" in node else node


@pytest.mark.parametrize("case", GOOD, ids=lambda p: p.stem)
def test_good_values_lint_and_render(case):
    helmkit.lint(CHART, values=[case])
    out = helmkit.kubeconform(helmkit.render(CHART, values=[case]))
    assert "Invalid: 0, Errors: 0" in out


@pytest.mark.parametrize("case", BAD, ids=lambda p: p.stem)
def test_bad_values_fail_lint_and_template_with_the_expected_message(case):
    expected = expectations(case)
    assert expected, f"{case.name} has no '# expect:' line"
    lint = helmkit.lint(CHART, values=[case], check=False)
    tmpl = helmkit.template(CHART, values=[case], check=False)
    assert lint.returncode != 0 and tmpl.returncode != 0
    for text in expected:
        assert text in lint.stdout + lint.stderr, f"lint output lacks {text!r}"
        assert text in tmpl.stderr, f"template output lacks {text!r}:\n{tmpl.stderr}"
    assert not tmpl.stdout.strip(), "nothing may be rendered when the values are invalid"


def test_set_on_the_command_line_is_validated_too():
    bad = helmkit.template(CHART, sets={"replicaCount": "two"}, check=False)
    assert "at '/replicaCount': got string, want integer" in bad.stderr


def test_prod_rule_is_conditional():
    ok = helmkit.template(CHART, sets={"environment": "prod", "replicaCount": 3, "image.tag": "1.0.0"})
    assert "replicas: 3" in ok.stdout
    dev = helmkit.template(CHART, sets={"environment": "dev", "replicaCount": 1})
    assert "replicas: 1" in dev.stdout


def test_a_closed_parent_schema_sees_the_subchart_and_a_closed_subchart_sees_global(tmp_path):
    """Helm checks the parent's schema against all values, and adds `global` to every subchart's values."""
    parent = tmp_path / "shop"
    shutil.copytree(CHART, parent / "charts" / "orders")
    (parent / "Chart.yaml").write_text("apiVersion: v2\nname: shop\nversion: 0.1.0\n"
                                       "dependencies:\n  - {name: orders, version: 0.3.0}\n")
    (parent / "values.schema.json").write_text('{"type": "object", "additionalProperties": false}')
    err = helmkit.template(parent, check=False).stderr
    assert re.search(r"^shop:\n- at '': additional properties .*'orders'", err, flags=re.M), err
    assert "orders:\n- at '': additional properties 'global' not allowed" in err

    # What a parent and a subchart must allow for this to work.
    (parent / "values.schema.json").write_text('{"type": "object", "additionalProperties": false, '
                                               '"properties": {"orders": {"type": "object"}, "global": {"type": "object"}}}')
    child = json.loads(json.dumps(SCHEMA))
    child["properties"]["global"] = {"type": "object"}
    (parent / "charts" / "orders" / "values.schema.json").write_text(json.dumps(child))
    assert "replicas: 2" in helmkit.render(parent)
