"""Integration test for the reusable-workflows lesson: the gate on a real cover profile of the orders service.

Author: Animesh Kumar Dubey

Runs the same two commands as the reusable workflow's last two steps: go test with
-coverprofile, then coverage_gate.py with a threshold.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from testkit import need

LESSON = Path(__file__).resolve().parents[2]
APP = LESSON.parents[1] / "apps" / "orders" / "go"
GATE = LESSON / "scripts" / "coverage_gate.py"


@pytest.fixture(scope="module")
def profile(tmp_path_factory):
    out = tmp_path_factory.mktemp("cover") / "coverage.out"
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    run = subprocess.run([need("go"), "test", "-covermode=atomic", f"-coverprofile={out}", "./..."], cwd=APP, env=env,
                         text=True, capture_output=True, timeout=600)
    assert run.returncode == 0, run.stdout + run.stderr
    return out


def gate(profile: Path, threshold: str, tmp_path: Path) -> tuple[subprocess.CompletedProcess, str]:
    output = tmp_path / "github_output"
    output.write_text("")
    run = subprocess.run([sys.executable, str(GATE), str(profile), "--threshold", threshold], text=True,
                         capture_output=True, env={**os.environ, "GITHUB_OUTPUT": str(output)})
    return run, output.read_text()


def test_gate_passes_at_the_callers_threshold(profile, tmp_path):
    run, output = gate(profile, "50", tmp_path)
    assert run.returncode == 0, run.stderr
    coverage = float(output.strip().removeprefix("coverage="))
    assert 50 <= coverage < 100
    # go tool cover -func prints the same total, rounded the same way.
    func = subprocess.run([need("go"), "tool", "cover", f"-func={profile}"], cwd=APP, text=True, capture_output=True, check=True)
    assert func.stdout.strip().splitlines()[-1].split()[-1] == f"{coverage}%"


def test_gate_fails_above_the_real_coverage(profile, tmp_path):
    run, output = gate(profile, "99.9", tmp_path)
    assert run.returncode == 1
    assert "is below the threshold of 99.9%" in run.stderr
    assert output.startswith("coverage=")
