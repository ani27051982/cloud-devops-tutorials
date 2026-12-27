"""Unit tests for promote.sh (with a stand-in kubectl that keeps one Rollout in a file) and canary_plan.py's command line.

Author: Animesh Kumar Dubey

The integration test promotes a real Rollout on kind; these tests walk through every
branch of the script: spec.paused, pause conditions, a canary between steps, a canary
with no step left, and a Rollout that is not paused.
"""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
PROMOTE = LESSON / "scripts" / "promote.sh"
PLAN_PY = LESSON / "scripts" / "canary_plan.py"
cp = cicdkit.load_module(PLAN_PY)

# kubectl -n NS get rollout NAME -o jsonpath={.a.b} | -o json ; kubectl -n NS patch rollout NAME ... -p PATCH
FAKE_KUBECTL = r'''
import json, os, sys

args = sys.argv[1:]
path = os.environ["ROLLOUT_FILE"]
with open(os.environ["KUBECTL_LOG"], "a") as log:
    log.write(" ".join(args) + "\n")
with open(path) as f:
    rollout = json.load(f)
assert args[:2] == ["-n", "prod"] and args[3:5] == ["rollout", "orders"], args
if args[2] == "get":
    out = args[args.index("-o") + 1]
    if out == "json":
        print(json.dumps(rollout))
        sys.exit(0)
    value = rollout
    for key in out[len("jsonpath={."):-1].split("."):
        value = value.get(key) if isinstance(value, dict) else None
    if value is None:
        value = ""
    sys.stdout.write("true" if value is True else "false" if value is False else
                     json.dumps(value) if isinstance(value, (dict, list)) else str(value))
elif args[2] == "patch":
    def merge(dst, src):
        for k, v in src.items():
            if v is None:
                dst.pop(k, None)
            elif isinstance(v, dict):
                merge(dst.setdefault(k, {}), v)
            else:
                dst[k] = v
    merge(rollout, json.loads(args[args.index("-p") + 1]))
    with open(path, "w") as f:
        json.dump(rollout, f)
'''

CANARY = {"spec": {"strategy": {"canary": {"steps": [{"setWeight": 20}, {"pause": {}}, {"setWeight": 60},
                                                     {"pause": {"duration": "30s"}}]}}},
          "status": {}}


def promote(stub_bin, tmp_path, rollout, *args):
    (tmp_path / "kubectl.py").write_text(FAKE_KUBECTL)
    (tmp_path / "rollout.json").write_text(json.dumps(rollout))
    stub_bin.add("kubectl", f'exec "{sys.executable}" "{tmp_path / "kubectl.py"}" "$@"\n')
    env = stub_bin.env(ROLLOUT_FILE=str(tmp_path / "rollout.json"), KUBECTL_LOG=str(tmp_path / "kubectl.log"))
    out = subprocess.run([str(PROMOTE), *(args or ("prod", "orders"))], env=env, text=True, capture_output=True,
                         timeout=60)
    after = json.loads((tmp_path / "rollout.json").read_text())
    patches = [line for line in (tmp_path / "kubectl.log").read_text().splitlines() if " patch " in line] \
        if (tmp_path / "kubectl.log").exists() else []
    return out, after, patches


def test_clears_spec_paused_and_the_pause_conditions(stub_bin, tmp_path):
    rollout = {"spec": {"paused": True, "strategy": {"blueGreen": {}}},
               "status": {"pauseConditions": [{"reason": "BlueGreenPause"}]}}
    out, after, patches = promote(stub_bin, tmp_path, rollout)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "promote: cleared the pause conditions of prod/orders"
    assert after == {"spec": {"paused": False, "strategy": {"blueGreen": {}}}, "status": {}}
    assert patches == [
        '-n prod patch rollout orders --type=merge -p {"spec":{"paused":false}}',
        '-n prod patch rollout orders --subresource=status --type=merge -p {"status":{"pauseConditions":null}}']


@pytest.mark.parametrize("index,expected_index,message", [
    (1, 2, "promote: moved prod/orders to step 2 of 4"),
    (None, 1, "promote: moved prod/orders to step 1 of 4"),     # no index yet counts as step 0
])
def test_moves_a_canary_one_step_on(stub_bin, tmp_path, index, expected_index, message):
    rollout = json.loads(json.dumps(CANARY))
    if index is not None:
        rollout["status"]["currentStepIndex"] = index
    out, after, patches = promote(stub_bin, tmp_path, rollout)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == message
    assert after["status"]["currentStepIndex"] == expected_index
    assert len(patches) == 1 and "--subresource=status" in patches[0]


def test_a_canary_past_its_last_step(stub_bin, tmp_path):
    rollout = json.loads(json.dumps(CANARY))
    rollout["status"]["currentStepIndex"] = 4
    out, after, patches = promote(stub_bin, tmp_path, rollout)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "promote: prod/orders has no step left to skip"
    assert patches == [] and after == rollout


def test_a_canary_without_steps(stub_bin, tmp_path):
    rollout = {"spec": {"strategy": {"canary": {"maxSurge": 1}}}, "status": {}}
    out, _, patches = promote(stub_bin, tmp_path, rollout)
    assert out.stdout.strip() == "promote: prod/orders has no step left to skip" and patches == []


def test_a_rollout_that_is_not_paused(stub_bin, tmp_path):
    rollout = {"spec": {"paused": False, "strategy": {"blueGreen": {}}}, "status": {}}
    out, after, patches = promote(stub_bin, tmp_path, rollout)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "promote: prod/orders is not paused"
    assert patches == [] and after == rollout


@pytest.mark.parametrize("args", [(), ("prod",)])
def test_promote_usage(args):
    out = subprocess.run([str(PROMOTE), *args], text=True, capture_output=True)
    assert out.returncode != 0 and "usage: promote.sh <namespace> <rollout>" in out.stderr


def test_plan_of_an_unknown_step_points_to_the_docs():
    rollout = {"spec": {"replicas": 5, "strategy": {"canary": {"steps": [{"analysis": {"templates": []}}]}}}}
    assert cp.plan(rollout)[0] == {"step": 0, "action": "analysis", "moves_on": "see the Argo Rollouts docs"}


def test_canary_plan_runs_as_a_program(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(PLAN_PY), str(LESSON / "manifests" / "canary" / "orders.yaml")])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(PLAN_PY), run_name="__main__")
    assert done.value.code == 0
    steps = json.loads(capsys.readouterr().out)
    assert steps[0]["action"] == "setWeight 20" and steps[0]["new_pods"] == 1 and steps[0]["old_pods"] == 4
    assert steps[-1]["action"] == "promote to stable" and steps[-1]["moves_on"] == "done"


@pytest.mark.parametrize("replicas,weight,max_surge,new,old", [
    # From TestApproximateWeightedNewStableReplicaCounts in Argo Rollouts v1.10.2.
    (1, 49, 0, 0, 1), (1, 50, 0, 1, 0), (1, 1, 1, 1, 1), (2, 1, 0, 1, 1), (2, 99, 1, 2, 1), (3, 25, 0, 1, 2),
    (3, 50, 0, 2, 1), (3, 25, 1, 1, 3), (3, 33, 1, 1, 2), (3, 50, 1, 2, 2), (10, 14, 0, 1, 9), (10, 15, 0, 2, 8),
    (0, 50, 1, 0, 0), (3, 100, 1, 3, 0), (3, 0, 1, 0, 3),
    # The lesson's service: 20 and 60 are exact, 25 is not rounded up to 2 pods, 10 borrows the surge pod.
    (5, 20, 1, 1, 4), (5, 60, 1, 3, 2), (5, 25, 1, 1, 4), (5, 10, 1, 1, 5),
])
def test_a_weight_becomes_the_closest_pod_counts(replicas, weight, max_surge, new, old):
    assert cp.pod_counts(replicas, weight, max_surge) == (new, old)


def test_plan_reports_the_share_a_weight_really_gets():
    canary = {"maxSurge": 1, "steps": [{"setWeight": 10}, {"pause": {}}, {"setWeight": 25}]}
    steps = cp.plan({"spec": {"replicas": 5, "strategy": {"canary": canary}}})
    assert [(s["new_pods"], s["old_pods"], s["exact"]) for s in steps[:3]] == [(1, 5, False), (1, 5, False), (1, 4, False)]


@pytest.mark.parametrize("value,replicas,pods", [(1, 5, 1), ("25%", 5, 2), ("25%", 4, 1), (None, 5, 2), ("2", 5, 2)])
def test_max_surge_percentages_round_up_and_default_to_25_percent(value, replicas, pods):
    assert cp.surge_pods(value, replicas) == pods


def test_peak_pods_with_a_percentage():
    strategy = {"rollingUpdate": {"maxSurge": "25%"}}
    assert cp.peak_pods({"kind": "Deployment", "spec": {"replicas": 10, "strategy": strategy}}) == 13
    assert cp.peak_pods({"kind": "Rollout", "spec": {"replicas": 10, "strategy": {"canary": {}}}}) == 13
