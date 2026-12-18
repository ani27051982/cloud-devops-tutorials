"""tfkit beyond the section tests: the environment, working copies, the TF wrapper, plans, goldens and tools.

Author: Animesh Kumar Dubey

terraform, tofu and docker are stand-ins here (see conftest.py), so each helper's
command line, working directory and environment are checked exactly.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import tfkit


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
def test_plugin_cache_comes_from_the_environment_or_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("TF_PLUGIN_CACHE_DIR", str(tmp_path / "cache"))
    assert tfkit.plugin_cache() == tmp_path / "cache" and (tmp_path / "cache").is_dir()
    monkeypatch.delenv("TF_PLUGIN_CACHE_DIR")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert tfkit.plugin_cache() == tmp_path / "home" / ".terraform.d" / "plugin-cache"
    assert (tmp_path / "home" / ".terraform.d" / "plugin-cache").is_dir()


class _Registry(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/.well-known/terraform.json" else 204)
        self.end_headers()


@pytest.fixture
def registry(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Registry)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setattr(tfkit, "IN_CI", False)
    monkeypatch.setattr(tfkit, "_REACHABLE", {})
    yield base
    srv.shutdown()
    srv.server_close()


def test_require_registry_is_a_no_op_in_ci(monkeypatch):
    monkeypatch.setattr(tfkit, "IN_CI", True)
    monkeypatch.setattr(tfkit, "REGISTRIES", {})  # would fail if it looked anything up
    tfkit.require_registry("terraform")


def test_require_registry_carries_on_and_remembers_a_registry_that_answers(registry, monkeypatch):
    monkeypatch.setattr(tfkit, "REGISTRIES", {"terraform": registry + "/.well-known/terraform.json"})
    tfkit.require_registry()
    assert tfkit._REACHABLE == {"terraform": True}
    monkeypatch.setattr(tfkit, "REGISTRIES", {"terraform": "http://127.0.0.1:1/never-asked"})
    tfkit.require_registry()  # answered from memory


def test_require_registry_skips_when_the_registry_does_not_answer_200(registry, monkeypatch):
    monkeypatch.setattr(tfkit, "REGISTRIES", {"tofu": registry + "/elsewhere"})
    with pytest.raises(pytest.skip.Exception, match=r"127\.0\.0\.1:\d+ is not reachable, so `tofu init` cannot run here"):
        tfkit.require_registry("tofu")


@pytest.mark.parametrize("url", ["http://127.0.0.1:1/.well-known/terraform.json", "nope://registry.example/x"])
def test_require_registry_skips_when_the_registry_cannot_be_reached(registry, monkeypatch, url):
    monkeypatch.setattr(tfkit, "REGISTRIES", {"terraform": url})
    with pytest.raises(pytest.skip.Exception, match="cannot run here"):
        tfkit.require_registry("terraform")
    assert tfkit._REACHABLE == {"terraform": False}


# ---------------------------------------------------------------------------
# working copies
# ---------------------------------------------------------------------------
def make_lesson(root: Path) -> Path:
    for rel, text in {"main.tf": "a", "vars.tofu": "b", "env/dev.tfvars": "c", "README.md": "r", "Makefile": "m",
                      "terraform.tfstate": "{}", "terraform.tfstate.backup": "{}", "tfplan": "p", "x.tfplan": "p",
                      ".terraform/providers/p": "bin", "tests/unit/test_x.py": "t", "docs/a.png": "d",
                      "out/f": "o", ".apply-in-progress": "", "terraform.tfstate.d/dev/s": "{}"}.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_copy_config_leaves_state_plans_tests_and_docs_behind(tmp_path):
    src = make_lesson(tmp_path / "lesson")
    dst = tmp_path / "work"
    (dst / "stale").mkdir(parents=True)
    (dst / "stale" / "old.tf").write_text("old")
    assert tfkit.copy_config(src, dst) == dst
    assert tree(dst) == ["env/dev.tfvars", "main.tf", "vars.tofu"]


def test_swap_config_replaces_the_configuration_and_keeps_the_state(tmp_path):
    dst = tmp_path / "work"
    (dst / ".terraform").mkdir(parents=True)
    for rel in ("old.tf", "old.tofu", "terraform.tfstate", ".terraform/lock", "out/plan.json"):
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        (dst / rel).write_text("kept" if "old" not in rel else "gone")
    src = tmp_path / "v2"
    src.mkdir()
    (src / "main.tf").write_text("new")
    (src / "terraform.tfstate").write_text("never copied")
    assert tfkit.swap_config(dst, src) == dst
    assert tree(dst) == [".terraform/lock", "main.tf", "out/plan.json", "terraform.tfstate"]
    assert (dst / "terraform.tfstate").read_text() == "kept"


def test_flat_joins_a_wrapped_diagnostic_into_one_line():
    text = "╷\n│ Error: Invalid value for variable\n│ \n│   on main.tf line 3:\n│ must be one of\n│ dev, prod.\n╵\n"
    assert tfkit.flat(text) == "Error: Invalid value for variable on main.tf line 3: must be one of dev, prod."


# ---------------------------------------------------------------------------
# the TF wrapper
# ---------------------------------------------------------------------------
@pytest.fixture
def tf(tools, tmp_path, monkeypatch):
    monkeypatch.setenv("TF_PLUGIN_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(tfkit, "IN_CI", True)  # no registry lookup
    wd = tmp_path / "wd"
    wd.mkdir()
    return tfkit.TF(wd, env={"TF_VAR_env": "dev"})


def test_tf_runs_in_its_folder_with_automation_settings(tf, tools, tmp_path):
    tf.init("-backend=false")
    (call,) = tools.calls()
    assert call["tool"] == "terraform" and call["args"] == ["init", "-input=false", "-no-color", "-backend=false"]
    assert call["cwd"] == str(tf.cwd)
    # the workflow's own TF_* variables (TF_GOLDEN_ACTUAL_DIR) pass through as well
    expected = {"TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1",
                "TF_PLUGIN_CACHE_DIR": str(tmp_path / "cache"), "TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE": "1",
                "PWD": str(tf.cwd), "TF_VAR_env": "dev"}
    assert call["env"].items() >= expected.items()
    tf.run("validate", env={"TF_LOG": "WARN"})
    assert tools.calls()[1]["env"]["TF_LOG"] == "WARN"


def test_tf_plan_apply_destroy_and_reads(tf, tools):
    tools.answer("terraform-show--json", json.dumps({"resource_changes": [{"address": "a"}]}))
    assert tf.plan_json("-var", "x=1", out="p1") == {"resource_changes": [{"address": "a"}]}
    tools.answer("terraform-plan", "│ Plan: 1 to add,\n│ 0 to change.\n", rc=2)
    assert tf.plan_exit("-refresh=false") == (2, "Plan: 1 to add, 0 to change.")
    tf.apply("-parallelism=1")
    tf.destroy()
    tools.answer("terraform-output--json", json.dumps({"url": {"value": "http://x", "sensitive": False},
                                                       "n": {"value": 2}}))
    assert tf.outputs() == {"url": "http://x", "n": 2}
    tools.answer("terraform-state-list", "local_file.b\n\nlocal_file.a\n")
    assert tf.state_list() == ["local_file.a", "local_file.b"]
    tools.answer("terraform-show--json", json.dumps({"values": {"root_module": {}}}))
    assert tf.show_json() == {"values": {"root_module": {}}}
    assert tools.argv() == [
        ["terraform", "plan", "-input=false", "-no-color", "-out=p1", "-var", "x=1"],
        ["terraform", "show", "-json", "p1"],
        ["terraform", "plan", "-input=false", "-no-color", "-detailed-exitcode", "-refresh=false"],
        ["terraform", "apply", "-input=false", "-no-color", "-auto-approve", "-parallelism=1"],
        ["terraform", "destroy", "-input=false", "-no-color", "-auto-approve"],
        ["terraform", "output", "-json"],
        ["terraform", "state", "list"],
        ["terraform", "show", "-json"],
    ]


def test_tf_raises_with_the_output_when_a_command_fails(tf, tools):
    tools.answer("terraform-apply", "", rc=1, err="Error: creating bucket: BucketAlreadyExists\n")
    with pytest.raises(AssertionError, match="BucketAlreadyExists"):
        tf.apply()
    assert tf.apply(check=False).returncode == 1


def test_tf_popen_streams_a_long_command(tf, tools):
    tools.answer("terraform-apply", "Apply complete! Resources: 1 added.\n")
    p = tf.popen("apply", "-auto-approve", env={"TF_LOG": "ERROR"})
    out, _ = p.communicate(timeout=30)
    assert p.returncode == 0 and "Apply complete!" in out
    (call,) = tools.calls()
    assert call["cwd"] == str(tf.cwd) and call["env"]["TF_LOG"] == "ERROR" and call["env"]["TF_INPUT"] == "0"


def test_tofu_is_the_same_wrapper(tools, tmp_path, monkeypatch):
    monkeypatch.setattr(tfkit, "IN_CI", True)
    tfkit.TF(tmp_path, "tofu").init()
    assert tools.argv() == [["tofu", "init", "-input=false", "-no-color"]]


# ---------------------------------------------------------------------------
# plans as data
# ---------------------------------------------------------------------------
NESTED = {
    "configuration": {"root_module": {"module_calls": {"env": {"module": {"module_calls": {"bucket": {"module": {
        "resources": [{"mode": "managed", "type": "aws_s3_bucket", "name": "this",
                       "expressions": {"bucket": {}, "tags": {}, "rules": {}, "force_destroy": {}}}]}}}}}}}},
    "resource_changes": [
        {"address": 'module.env["dev"].module.bucket.aws_s3_bucket.this', "module_address": 'module.env["dev"].module.bucket',
         "mode": "managed", "type": "aws_s3_bucket", "name": "this",
         "change": {"actions": ["no-op"], "importing": {"id": "dev-bucket"},
                    "after": {"bucket": "dev-bucket", "tags": {"env": "dev"}, "rules": [{"a": 1}], "force_destroy": None}}},
        {"address": "aws_s3_bucket.orphan", "mode": "managed", "type": "aws_s3_bucket", "name": "orphan",
         "change": {"actions": ["delete"], "after": None}},
        {"address": "data.aws_caller_identity.me", "mode": "data", "type": "aws_caller_identity", "name": "me",
         "change": {"actions": ["read"], "after": {"id": "1"}}},
    ],
    "resource_drift": [{"address": "aws_s3_bucket.orphan", "change": {"actions": ["update"]}}],
}


def test_normalise_plan_follows_nested_modules_and_marks_imports():
    n = tfkit.normalise_plan(NESTED)
    assert n == {"resource_changes": [
        {"address": "aws_s3_bucket.orphan", "actions": ["delete"]},
        {"address": "data.aws_caller_identity.me", "actions": ["read"], "after": {}},
        {"address": 'module.env["dev"].module.bucket.aws_s3_bucket.this', "actions": ["no-op"], "importing": True,
         "after": {"bucket": "dev-bucket", "tags": {"env": "dev"}}},
    ], "output_changes": {}, "variables": {}}
    without = tfkit.normalise_plan(NESTED, values=False)
    assert all("after" not in r for r in without["resource_changes"])


def test_scalar_values_are_the_ones_a_golden_keeps():
    assert tfkit._scalar("a") and tfkit._scalar(1) and tfkit._scalar(1.5) and tfkit._scalar(True)
    assert tfkit._scalar(["a", 1]) and tfkit._scalar({"k": "v"})
    assert not tfkit._scalar([{"a": 1}]) and not tfkit._scalar({"k": [1]}) and not tfkit._scalar(None)


def test_changed_and_drift():
    assert tfkit.actions(NESTED)["data.aws_caller_identity.me"] == ["read"]
    assert tfkit.changed(NESTED) == {"aws_s3_bucket.orphan": ["delete"]}
    assert tfkit.drift(NESTED) == {"aws_s3_bucket.orphan": ["update"]}
    assert tfkit.drift({}) == {}


def test_golden_json_prints_a_diff_and_keeps_the_actual_plan(tmp_path, monkeypatch, capsys):
    test_file = tmp_path / "03-modules" / "tests" / "regression" / "test_x.py"
    (test_file.parent / "golden").mkdir(parents=True)
    (test_file.parent / "golden" / "plan.json").write_text('{\n  "a": 1\n}\n')
    tfkit.golden_json(str(test_file), "plan.json", {"a": 1})
    assert capsys.readouterr().out == ""

    actual = tmp_path / "actual"
    monkeypatch.setenv("TF_GOLDEN_ACTUAL_DIR", str(actual))
    monkeypatch.delenv("UPDATE_GOLDEN", raising=False)
    with pytest.raises(AssertionError, match="plan.json changed"):
        tfkit.golden_json(str(test_file), "plan.json", {"a": 2})
    out = capsys.readouterr().out
    assert "--- golden/plan.json\n+++ actual\n" in out and '-  "a": 1\n+  "a": 2\n' in out
    assert (actual / "03-modules--plan.json").read_text() == '{\n  "a": 2\n}\n'

    monkeypatch.delenv("TF_GOLDEN_ACTUAL_DIR")
    with pytest.raises(AssertionError):
        tfkit.golden_json(str(test_file), "plan.json", {"a": 3})
    assert "+  \"a\": 3" in capsys.readouterr().out

    monkeypatch.setenv("UPDATE_GOLDEN", "1")
    tfkit.golden_json(str(test_file), "plan.json", {"a": 4})
    assert (test_file.parent / "golden" / "plan.json").read_text() == '{\n  "a": 4\n}\n'


# ---------------------------------------------------------------------------
# Moto and tool containers
# ---------------------------------------------------------------------------
def test_moto_server_yields_an_endpoint_that_answers_and_removes_the_container(tools):
    with tfkit.moto_server() as endpoint:
        with urllib.request.urlopen(endpoint + "/moto-api/", timeout=5) as r:
            assert r.status == 200
    run, rm = tools.argv()
    port = endpoint.rsplit(":", 1)[1]
    assert run[:4] == ["docker", "run", "-d", "--name"] and run[-3:] == ["-p", f"127.0.0.1:{port}:5000", tfkit.MOTO_IMAGE]
    assert rm == ["docker", "rm", "-f", run[4]]


def test_write_tfbackend(tmp_path):
    p = tfkit.write_tfbackend(tmp_path / "moto.tfbackend", "http://127.0.0.1:5123")
    assert p.read_text() == ("# Generated by the tests: Moto on a random port.\n"
                             'endpoints  = { s3 = "http://127.0.0.1:5123" }\n'
                             'access_key = "test"\nsecret_key = "test"\n')


def test_docker_tool_and_aws_cli(tools, tmp_path):
    tools.answer("docker-run---rm", '{"ok": true}\n', rc=1)
    p = tfkit.docker_tool(tfkit.CONFTEST_IMAGE, tmp_path, ["test", "plan.json"])
    assert p.returncode == 1 and p.stdout == '{"ok": true}\n'
    with pytest.raises(AssertionError, match="command failed"):
        tfkit.docker_tool(tfkit.CONFTEST_IMAGE, tmp_path, ["verify"], check=True)
    tools.answer("docker-run---rm", '{"Buckets": []}\n')
    assert json.loads(tfkit.aws_cli("http://127.0.0.1:5123", "s3api", "list-buckets").stdout) == {"Buckets": []}
    argv = tools.argv()
    assert argv[0] == ["docker", "run", "--rm", "-v", f"{tmp_path}:/src:ro", "-w", "/src", tfkit.CONFTEST_IMAGE,
                       "test", "plan.json"]
    assert argv[2] == ["docker", "run", "--rm", "--network", "host", "-e", "AWS_ACCESS_KEY_ID=test",
                       "-e", "AWS_SECRET_ACCESS_KEY=test", "-e", "AWS_DEFAULT_REGION=us-east-1", tfkit.AWS_CLI_IMAGE,
                       "--endpoint-url", "http://127.0.0.1:5123", "--output", "json", "s3api", "list-buckets"]
