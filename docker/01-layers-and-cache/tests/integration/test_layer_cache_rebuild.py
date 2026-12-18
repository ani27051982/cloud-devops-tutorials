"""Measure the build cache: edit the code, rebuild, and read which steps ran and which were CACHED.

Author: Animesh Kumar Dubey

Each test works on a copy of apps/orders/python in a temporary folder, so the
edits never touch the repository.
"""

import json
import shutil
import uuid
from pathlib import Path

import pytest

from dockerlib import ORDERS, build, build_steps, history

LESSON = Path(__file__).resolve().parents[2]
PLAN = LESSON / "tests" / "regression" / "golden" / "layer_plan.json"


@pytest.fixture()
def context(tmp_path):
    ctx = tmp_path / "python"
    shutil.copytree(ORDERS / "python", ctx, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return ctx


def edit(path: Path) -> None:
    path.write_text(path.read_text() + f"\n# edit {uuid.uuid4().hex}\n")


def rebuild_after(ctx: Path, dockerfile: str, change, build_args: dict | None = None) -> dict[str, dict]:
    tag = f"cdt-docker/layers:{dockerfile.split('.')[-1]}"
    build(tag, ctx, LESSON / dockerfile)
    change()
    steps = build_steps(build(tag, ctx, LESSON / dockerfile, build_args=build_args))
    return {s["step"]: s for s in steps if not s["step"].startswith("FROM")}


def test_fast_code_change_reuses_the_dependency_layer(context):
    steps = rebuild_after(context, "Dockerfile.fast", lambda: edit(context / "orders" / "app.py"))
    assert steps["RUN pip install -r requirements.txt"]["cached"]
    assert steps["COPY requirements.txt ."]["cached"]
    assert not steps["COPY orders/ ./orders/"]["cached"]
    assert [s for s, v in steps.items() if not v["cached"]] == ["COPY orders/ ./orders/"]


def test_slow_code_change_reinstalls_the_dependencies(context):
    steps = rebuild_after(context, "Dockerfile.slow", lambda: edit(context / "orders" / "app.py"))
    assert not steps["COPY . ."]["cached"]
    assert not steps["RUN pip install -r requirements.txt"]["cached"]


def test_new_version_number_only_busts_the_slow_build(context):
    slow = rebuild_after(context, "Dockerfile.slow", lambda: None, build_args={"VERSION": uuid.uuid4().hex[:8]})
    fast = rebuild_after(context, "Dockerfile.fast", lambda: None, build_args={"VERSION": uuid.uuid4().hex[:8]})
    assert not slow["RUN pip install -r requirements.txt"]["cached"]
    assert all(v["cached"] for v in fast.values()), fast


def test_dockerignored_file_change_busts_nothing(context):
    steps = rebuild_after(context, "Dockerfile.slow", lambda: edit(context / "tests" / "test_app.py"))
    assert all(v["cached"] for v in steps.values()), "tests/ is in .dockerignore: it is not in the context"


@pytest.mark.parametrize("dockerfile", ["Dockerfile.fast", "Dockerfile.slow"])
def test_history_has_the_planned_layers(context, dockerfile):
    tag = f"cdt-docker/layers:{dockerfile.split('.')[-1]}"
    build(tag, context, LESSON / dockerfile)
    base = history("python:3.13.18-slim-trixie")
    own = list(reversed(history(tag)[: len(history(tag)) - len(base)]))
    planned = json.loads(PLAN.read_text())[dockerfile]
    assert [r["CreatedBy"].split()[0] for r in own] == [p["instruction"].split()[0] for p in planned]
    writes = [r["Size"] > 0 for r in own]
    for wrote, p in zip(writes, planned):
        assert wrote <= p["writes_layer"], "only COPY, ADD, RUN and WORKDIR may add bytes"
    # COPY and RUN always write; WORKDIR writes a layer on the containerd store but not on the classic one.
    assert sum(writes) >= 2
