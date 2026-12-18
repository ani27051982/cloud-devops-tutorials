"""Integration tests for the matrix-and-caching lesson: what the cached folders buy, and the smoke step per store.

Author: Animesh Kumar Dubey

actions/cache saves GOCACHE and GOMODCACHE as a tarball and restores them on the
next run, possibly on another machine at another path. Here a second go test with
the same GOCACHE reports every package as (cached), and so does a run with a copy
of that folder at a new path, which is what a restored cache is.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from testkit import need

LESSON = Path(__file__).resolve().parents[2]
APP = LESSON.parents[1] / "apps" / "orders" / "go"


def go_test(gocache: Path) -> str:
    env = {**os.environ, "GOCACHE": str(gocache), "GOFLAGS": "-mod=readonly"}
    env.pop("DATABASE_URL", None)
    out = subprocess.run([need("go"), "test", "./..."], cwd=APP, env=env, text=True, capture_output=True, timeout=600)
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout


def test_second_run_and_restored_cache_are_cached(tmp_path):
    first = go_test(tmp_path / "gocache")
    assert "(cached)" not in first
    assert "(cached)" in go_test(tmp_path / "gocache")
    restored = tmp_path / "restored-on-another-runner"
    shutil.copytree(tmp_path / "gocache", restored)
    assert "(cached)" in go_test(restored)


@pytest.fixture(scope="module")
def orders_binary(tmp_path_factory):
    out = tmp_path_factory.mktemp("bin") / "orders"
    subprocess.run([need("go"), "build", "-o", str(out), "."], cwd=APP, check=True, timeout=600)
    return out


def smoke(binary: Path, store: str, port: int) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ["PATH"], "PORT": str(port)}
    return subprocess.run([str(LESSON / "scripts" / "smoke.sh"), str(binary), store], env=env, text=True,
                          capture_output=True, timeout=60)


def test_smoke_memory(orders_binary):
    from testkit import free_port

    out = smoke(orders_binary, "memory", free_port())
    assert out.returncode == 0, out.stderr
    assert "smoke: store=memory, order 1 created and read back" in out.stdout


def test_smoke_catches_the_wrong_store(orders_binary):
    from testkit import free_port

    out = smoke(orders_binary, "postgres", free_port())
    assert out.returncode == 1
    assert "store is memory, expected postgres" in out.stderr
