"""Unit tests for the actions-anatomy lesson: lint, rules, the job graph and the scripts the workflow calls.

Author: Animesh Kumar Dubey
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
WF_PATH = LESSON / "workflows" / "ci.yml"
WF = cicdkit.load_workflow(WF_PATH)
VERSION_SH = LESSON / "scripts" / "compute-version.sh"
plan = cicdkit.load_module(LESSON / "scripts" / "plan.py")
summarize = cicdkit.load_module(LESSON / "scripts" / "summarize.py")


def test_actionlint_is_clean():
    out = cicdkit.actionlint_lesson(LESSON)
    assert out.returncode == 0, out.stdout + out.stderr


def test_repository_rules():
    assert cicdkit.rule_problems(WF, allowed_writes={"build": {"packages"}}) == []


def test_rules_catch_the_usual_mistakes():
    bad = {"on": {"push": None}, "jobs": {"x": {"runs-on": "ubuntu-latest", "permissions": {"contents": "write"},
                                                 "steps": [{"uses": "actions/checkout@main"},
                                                           {"run": "echo ${{ github.event.pull_request.title }}"}]}}}
    problems = "\n".join(cicdkit.rule_problems(bad))
    for text in ["no top-level permissions", "no concurrency group", "grants write", "no timeout-minutes",
                 "moving image", "unpinned action: actions/checkout@main", "untrusted event text"]:
        assert text in problems


def test_events_and_inputs():
    on = cicdkit.triggers(WF)
    assert set(on) == {"push", "pull_request", "workflow_dispatch"}
    assert on["push"]["tags"] == ["v*"]
    assert on["workflow_dispatch"]["inputs"]["publish"]["type"] == "boolean"


def test_outputs_flow_between_jobs():
    assert cicdkit.output_problems(WF, LESSON) == []
    broken = json.loads(json.dumps(WF))
    broken["jobs"]["build"]["if"] = "needs.meta.outputs.should_publish == 'true'"
    assert "job meta has no output should_publish" in "\n".join(cicdkit.output_problems(broken, LESSON))


def test_only_build_can_write_and_only_packages():
    for jid, job in WF["jobs"].items():
        assert cicdkit.write_permissions(job.get("permissions")) == ({"packages"} if jid == "build" else set())


def test_untrusted_values_reach_scripts_through_env_only():
    for _, script in cicdkit.run_scripts(WF):
        assert "${{" not in script, "expressions in run: are pasted into the script before bash parses it"


def run_version(env: dict, tmp_path: Path) -> tuple[subprocess.CompletedProcess, dict]:
    out_file = tmp_path / "out"
    out_file.write_text("")
    proc = subprocess.run(["bash", str(VERSION_SH)], env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out_file), **env},
                          text=True, capture_output=True)
    outputs = dict(line.split("=", 1) for line in out_file.read_text().splitlines() if "=" in line)
    return proc, outputs


SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("event,ref,force,version,publish", [
    ("push", "refs/tags/v1.4.2", "", "1.4.2", "true"),
    ("push", "refs/tags/v2.0.0-rc.1", "", "2.0.0-rc.1", "true"),
    ("push", "refs/heads/main", "", "main-0123456", "true"),
    ("pull_request", "refs/pull/42/merge", "", "pr42-0123456", "false"),
    ("workflow_dispatch", "refs/heads/feature/fast-checkout", "false", "feature-fast-checkout-0123456", "false"),
    ("workflow_dispatch", "refs/heads/feature/fast-checkout", "true", "feature-fast-checkout-0123456", "true"),
])
def test_compute_version(tmp_path, event, ref, force, version, publish):
    proc, outputs = run_version({"EVENT_NAME": event, "REF": ref, "SHA": SHA, "FORCE_PUBLISH": force}, tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert outputs == {"version": version, "publish": publish}


@pytest.mark.parametrize("ref,message", [("refs/tags/v1.2", "is not SemVer"), ("refs/tags/release-1", "unsupported event")])
def test_compute_version_rejects_bad_tags(tmp_path, ref, message):
    proc, outputs = run_version({"EVENT_NAME": "push", "REF": ref, "SHA": SHA}, tmp_path)
    assert proc.returncode == 1 and message in proc.stderr and outputs == {}


def test_summary_table_and_exit_code():
    table, code = summarize.summarize({"meta": {"result": "success", "outputs": {"version": "pr42-0123456", "publish": "false"}},
                                       "build": {"result": "skipped", "outputs": {}},
                                       "test": {"result": "success", "outputs": {}}})
    assert code == 0
    assert "| meta | ok | publish=false, version=pr42-0123456 |" in table
    assert "| build | skipped | - |" in table
    assert summarize.summarize({"test": {"result": "failure"}})[1] == 1
    assert summarize.summarize({"test": {"result": "cancelled"}})[1] == 1


@pytest.mark.parametrize("expr,expected", [
    ("github.event_name == 'PUSH'", True),          # string comparison ignores case
    ("'1' == 1", True),                             # mixed types compare as numbers
    ("null == 0", True),
    ("inputs.publish || false", False),             # || returns an operand, not a bool
    ("inputs.missing && 'x'", None),
    ("contains(github.ref, 'HEADS')", True),
    ("startsWith(github.ref, 'refs/tags/v')", False),
    ("format('{0}-{1}', 'pr', 42)", "pr-42"),
    ("github['event_name'] != 'pull_request'", True),
    ("!(1 < 2) || 3 >= 3", True),
])
def test_expression_semantics(expr, expected):
    ev = plan.Evaluator({"github": {"event_name": "push", "ref": "refs/heads/main"}, "inputs": {}})
    assert ev.evaluate(expr) == expected


def test_a_failed_test_skips_build_but_not_summary():
    ctx = {"github": {"event_name": "push", "ref": "refs/heads/main"}, "inputs": {}}
    result = plan.plan(WF, ctx, {"meta": {"outputs": {"publish": "true", "version": "main-0123456"}},
                                 "test": {"result": "failure"}})
    assert {j: r["result"] for j, r in result.items()} == {
        "meta": "success", "lint": "success", "test": "failure", "build": "skipped", "summary": "success"}


def runs(event: str, *refs: str) -> list[dict]:
    """The github context of one run per ref, in the order they arrive."""
    return [{"github": {"event_name": event, "ref": ref, "run_id": 9000 + i}, "inputs": {}} for i, ref in enumerate(refs)]


def test_every_push_to_main_finishes_even_when_three_arrive_during_one_run():
    main = "refs/heads/main"
    assert plan.admit(WF, runs("push", main, main, main, main)) == ["finishes"] * 4
    assert plan.admit(WF, runs("workflow_dispatch", main, main, main)) == ["finishes"] * 3


def test_a_newer_push_to_a_pull_request_cancels_only_that_pull_requests_run():
    refs = ["refs/pull/42/merge", "refs/pull/43/merge", "refs/pull/42/merge"]
    assert plan.admit(WF, runs("pull_request", *refs)) == ["cancelled", "finishes", "finishes"]


@pytest.mark.parametrize("conf,expected", [
    # GitHub's default: one running, one pending; the third push cancels the second although cancel-in-progress is false.
    ({"group": "ci-${{ github.ref }}", "cancel-in-progress": False}, ["finishes", "cancelled", "cancelled", "finishes"]),
    ("ci-${{ github.ref }}", ["finishes", "cancelled", "cancelled", "finishes"]),
    ({"group": "ci-${{ github.ref }}", "cancel-in-progress": True}, ["cancelled", "cancelled", "cancelled", "finishes"]),
    ({"group": "ci-${{ github.ref }}", "queue": "max"}, ["finishes"] * 4),
    (None, ["finishes"] * 4),
], ids=["not-cancelling", "plain-string", "cancelling", "queue-max", "no-group"])
def test_what_github_does_with_four_pushes_to_one_ref(conf, expected):
    wf = {"concurrency": conf} if conf else {}
    assert plan.admit(wf, runs("push", *["refs/heads/main"] * 4)) == expected


def test_queue_max_holds_one_hundred_pending_runs_and_group_names_ignore_case():
    wf = {"concurrency": {"group": "Deploy-${{ github.ref }}", "queue": "max"}}
    refs = ["refs/heads/main", "refs/heads/MAIN"] * 51
    assert plan.admit(wf, runs("push", *refs)) == ["finishes"] * 101 + ["cancelled"]


def test_version_script_passes_shellcheck():
    out = cicdkit.shellcheck(VERSION_SH)
    assert out.returncode == 0, out.stdout
