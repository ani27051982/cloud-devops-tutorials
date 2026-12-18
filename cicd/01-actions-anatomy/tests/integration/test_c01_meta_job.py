"""Integration test for the actions-anatomy lesson: run the meta job's real script, then plan the rest of the run.

Author: Animesh Kumar Dubey

This is the data flow GitHub performs: the step writes key=value lines to the
file named by $GITHUB_OUTPUT, the job maps them to job outputs, and the build
job's `if:` reads them through the needs context.
"""

import os
import subprocess
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
WF = cicdkit.load_workflow(LESSON / "workflows" / "ci.yml")
plan = cicdkit.load_module(LESSON / "scripts" / "plan.py")
SHA = "89abcdef0123456789abcdef0123456789abcdef"


def run_meta_step(tmp_path: Path, github: dict, inputs: dict) -> dict:
    step = next(s for s in WF["jobs"]["meta"]["steps"] if s.get("id") == "version")
    ctx = {"github": {**github, "sha": SHA}, "inputs": inputs}
    env = {k: plan.as_string(plan.Evaluator(ctx).evaluate(v)) for k, v in step["env"].items()}
    out = tmp_path / "github_output"
    out.write_text("")
    subprocess.run(["bash", "-c", step["run"]], cwd=LESSON.parents[1], check=True, text=True, capture_output=True,
                   env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out), **env})
    step_outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
    job_outputs = {name: plan.as_string(plan.Evaluator({"steps": {"version": {"outputs": step_outputs}}}).evaluate(expr))
                   for name, expr in WF["jobs"]["meta"]["outputs"].items()}
    return plan.plan(WF, ctx, {"meta": {"outputs": job_outputs}})


@pytest.mark.parametrize("github,inputs,build,version", [
    ({"event_name": "push", "ref": "refs/tags/v3.1.0"}, {}, "success", "3.1.0"),
    ({"event_name": "pull_request", "ref": "refs/pull/7/merge"}, {}, "skipped", "pr7-89abcde"),
    ({"event_name": "workflow_dispatch", "ref": "refs/heads/hotfix"}, {"publish": True}, "success", "hotfix-89abcde"),
    ({"event_name": "workflow_dispatch", "ref": "refs/heads/hotfix"}, {}, "skipped", "hotfix-89abcde"),
])
def test_meta_outputs_drive_the_build_job(tmp_path, github, inputs, build, version):
    result = run_meta_step(tmp_path, github, inputs)
    assert result["meta"]["outputs"]["version"] == version
    assert result["build"]["result"] == build
    assert result["summary"]["result"] == "success", "summary has if: always()"
