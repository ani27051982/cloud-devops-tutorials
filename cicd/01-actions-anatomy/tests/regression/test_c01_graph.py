"""Regression tests for the actions-anatomy lesson: the job graph and the run plan per event, as golden files.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

import cicdkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
WF = cicdkit.load_workflow(LESSON / "workflows" / "ci.yml")
plan = cicdkit.load_module(LESSON / "scripts" / "plan.py")


def test_needs_graph():
    graph = cicdkit.needs_graph(WF)
    golden(__file__, "needs-graph.json", {
        "needs": graph,
        "waves": cicdkit.levels(graph),
        "if": {j: d.get("if", "success()") for j, d in WF["jobs"].items()},
        "outputs": {j: d.get("outputs", {}) for j, d in WF["jobs"].items()},
        "timeouts": {j: d.get("timeout-minutes") for j, d in WF["jobs"].items()},
    })


def test_plans_per_event():
    cases = {
        "push-tag": ({"event_name": "push", "ref": "refs/tags/v1.4.2"}, {}, {"publish": "true", "version": "1.4.2"}),
        "push-main": ({"event_name": "push", "ref": "refs/heads/main"}, {}, {"publish": "true", "version": "main-0123456"}),
        "pull-request": ({"event_name": "pull_request", "ref": "refs/pull/42/merge"}, {}, {"publish": "false", "version": "pr42-0123456"}),
        "dispatch": ({"event_name": "workflow_dispatch", "ref": "refs/heads/x"}, {"publish": False}, {"publish": "false", "version": "x-0123456"}),
    }
    out = {}
    for name, (github, inputs, meta) in cases.items():
        result = plan.plan(WF, {"github": github, "inputs": inputs}, {"meta": {"outputs": meta}})
        out[name] = {j: r["result"] for j, r in result.items()}
    golden(__file__, "plans.json", out)


def test_concurrency_per_event():
    def three(event: str, ref: str) -> list[dict]:
        return [{"github": {"event_name": event, "ref": ref, "run_id": n}, "inputs": {}} for n in (101, 102, 103)]

    out = {}
    for event, ref in (("push", "refs/heads/main"), ("push", "refs/tags/v1.4.2"),
                       ("workflow_dispatch", "refs/heads/x"), ("pull_request", "refs/pull/42/merge")):
        contexts = three(event, ref)
        out[f"{event} {ref}"] = {"groups": [plan.concurrency(WF, c)["group"] for c in contexts],
                                 "three runs at once": plan.admit(WF, contexts)}
    golden(__file__, "concurrency.json", out)
