"""Unit tests for the command lines of this lesson: matrix_expand.py on the workflow, and smoke.sh on a stand-in service.

Author: Animesh Kumar Dubey

smoke.sh runs here against a small stand-in for the orders binary (the section's
fake_orders fixture), so its checks are tested without Go or a database; the
integration tests run it against the real binary.
"""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from testkit import free_port

LESSON = Path(__file__).resolve().parents[2]
SMOKE = LESSON / "scripts" / "smoke.sh"
EXPAND = LESSON / "scripts" / "matrix_expand.py"


def run_expand(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(EXPAND), *argv])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(EXPAND), run_name="__main__")
    return done.value.code


def test_expand_prints_the_jobs_of_the_workflow(monkeypatch, capsys):
    assert run_expand(monkeypatch, str(LESSON / "workflows" / "test-matrix.yml")) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert jobs and all(set(j) == {"name", "matrix"} for j in jobs)
    stores = {j["matrix"].get("store") for j in jobs}
    assert {"memory", "postgres"} <= stores


def test_expand_takes_a_job_id(tmp_path, monkeypatch, capsys):
    wf = tmp_path / "wf.yml"
    wf.write_text("jobs:\n  first:\n    runs-on: x\n  second:\n    name: go ${{ matrix.go }}\n"
                  "    strategy:\n      matrix:\n        go: ['1.25', '1.26']\n")
    assert run_expand(monkeypatch, str(wf), "second") == 0
    assert json.loads(capsys.readouterr().out) == [
        {"name": "go 1.25", "matrix": {"go": "1.25"}}, {"name": "go 1.26", "matrix": {"go": "1.26"}}]


def smoke(stub_bin, binary, store, **env):
    if env.get("FAKE_BROKEN"):
        stub_bin.add("sleep", "exit 0\n")   # a service that has exited: no need to wait out the readiness loop
    return subprocess.run([str(SMOKE), str(binary), store], env=stub_bin.env(PORT=str(free_port()), **env),
                          text=True, capture_output=True, timeout=60)


def test_smoke_creates_and_reads_back_an_order(stub_bin, fake_orders):
    out = smoke(stub_bin, fake_orders, "memory")
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "smoke: store=memory, order 1 created and read back"


def test_smoke_fails_on_the_wrong_store(stub_bin, fake_orders):
    out = smoke(stub_bin, fake_orders, "postgres")
    assert out.returncode == 1
    assert "smoke: store is memory, expected postgres (check DATABASE_URL)" in out.stderr


def test_smoke_prints_the_log_of_a_service_that_never_gets_ready(stub_bin, fake_orders):
    out = smoke(stub_bin, fake_orders, "memory", FAKE_BROKEN="1")
    assert out.returncode == 1
    assert "smoke: the service never became ready; its log:" in out.stderr
    assert "listen: address already in use" in out.stderr


def test_smoke_fails_when_the_order_is_not_read_back(stub_bin, fake_orders):
    out = smoke(stub_bin, fake_orders, "memory", FAKE_FORGET="1")
    assert out.returncode != 0
    assert "created and read back" not in out.stdout


@pytest.mark.parametrize("args", [[], ["./orders"]])
def test_smoke_usage(args):
    out = subprocess.run([str(SMOKE), *args], text=True, capture_output=True)
    assert out.returncode != 0
    assert "usage: smoke.sh <orders binary> <memory|postgres>" in out.stderr
