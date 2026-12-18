"""Unit tests for the command lines of this lesson: services_to_docker.py on the workflow, and db-smoke.sh.

Author: Animesh Kumar Dubey

db-smoke.sh runs here against a stand-in for the orders binary (the section's
fake_orders fixture) that keeps its orders in a file, so a restart keeps them the
way PostgreSQL does; docker is a stand-in too. The integration tests run the script
against the real binary and a real PostgreSQL container.
"""

import os
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from testkit import free_port

LESSON = Path(__file__).resolve().parents[2]
WF = LESSON / "workflows" / "integration-db.yml"
S2D = LESSON / "scripts" / "services_to_docker.py"
DB_SMOKE = LESSON / "scripts" / "db-smoke.sh"


def run_s2d(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(S2D), *argv])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(S2D), run_name="__main__")
    return done.value.code


def test_services_to_docker_on_the_runner_job(monkeypatch, capsys):
    assert run_s2d(monkeypatch, str(WF), "on-runner", "--prefix", "t", "--host-port", "5432=55432") == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "docker network create t-net"
    run = shlex.split(lines[1])
    assert run[:4] == ["docker", "run", "--detach", "--name"] and "t-net" in run
    assert "55432:5432" in run, "--host-port moves the published port"
    assert lines[-1].startswith("# steps run on the runner VM; they reach: ")
    assert '"host": "localhost"' in lines[-1]


def test_services_to_docker_in_a_container_job(monkeypatch, capsys):
    assert run_s2d(monkeypatch, str(WF), "in-container") == 0
    out = capsys.readouterr().out
    assert "docker network create gha-net" in out
    assert "--publish" not in out
    assert "# steps run in the job container on the same network; they reach: " in out


def db_smoke(stub_bin, binary, state, **env):
    if env.get("FAKE_BROKEN"):
        stub_bin.add("sleep", "exit 0\n")   # a service that has exited: no need to wait out the readiness loop
    stub_bin.add("docker", 'printf "%s\\n" "$*" >>"$DOCKER_LOG"; echo 1\n')
    full = {"DATABASE_URL": "postgres://orders:orders@localhost:5432/orders", "FAKE_STORE": "postgres",
            "FAKE_STATE": str(state), "PORT": str(free_port()), "DOCKER_LOG": str(state.parent / "docker.log"), **env}
    return subprocess.run([str(DB_SMOKE), str(binary)], env=stub_bin.env(**full), text=True, capture_output=True,
                          timeout=60)


def test_db_smoke_order_survives_a_restart(stub_bin, fake_orders, tmp_path):
    out = db_smoke(stub_bin, fake_orders, tmp_path / "orders.json")
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "db-smoke: order 1 survived a restart (store=postgres)"
    assert not (tmp_path / "docker.log").exists(), "docker is used only with PG_CONTAINER"


def test_db_smoke_counts_rows_with_psql_in_the_container(stub_bin, fake_orders, tmp_path):
    out = db_smoke(stub_bin, fake_orders, tmp_path / "orders.json", PG_CONTAINER="pg1", PGUSER="app")
    assert out.returncode == 0, out.stderr
    assert "db-smoke: psql in the service container counts 1 order(s)" in out.stdout
    assert (tmp_path / "docker.log").read_text() == "exec pg1 psql -U app -d orders -tAc SELECT count(*) FROM orders\n"


def test_db_smoke_rejects_the_memory_store(stub_bin, fake_orders, tmp_path):
    out = db_smoke(stub_bin, fake_orders, tmp_path / "orders.json", FAKE_STORE="memory")
    assert out.returncode == 1
    assert "db-smoke: store is memory, expected postgres (is DATABASE_URL set?)" in out.stderr


def test_db_smoke_catches_orders_lost_on_restart(stub_bin, fake_orders, tmp_path):
    out = db_smoke(stub_bin, fake_orders, tmp_path / "orders.json", FAKE_STATE="")   # no file: kept in memory only
    assert out.returncode == 1
    assert "db-smoke: order 1 is gone after a restart" in out.stderr


def test_db_smoke_prints_the_log_of_a_service_that_never_gets_ready(stub_bin, fake_orders, tmp_path):
    out = db_smoke(stub_bin, fake_orders, tmp_path / "orders.json", FAKE_BROKEN="1")
    assert out.returncode == 1
    assert "db-smoke: the service never became ready; its log:" in out.stderr
    assert "listen: address already in use" in out.stderr


def test_db_smoke_needs_a_binary_and_a_database_url(tmp_path):
    no_args = subprocess.run([str(DB_SMOKE)], text=True, capture_output=True)
    assert no_args.returncode != 0 and "usage: db-smoke.sh <orders binary>" in no_args.stderr
    env = {"PATH": os.environ["PATH"]}   # nothing else: no DATABASE_URL
    no_url = subprocess.run([str(DB_SMOKE), str(tmp_path / "orders")], env=env, text=True, capture_output=True)
    assert no_url.returncode != 0 and "DATABASE_URL must point at the PostgreSQL service" in no_url.stderr
