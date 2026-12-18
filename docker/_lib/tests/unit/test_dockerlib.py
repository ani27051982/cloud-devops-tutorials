"""Unit tests for dockerlib: Dockerfile parsing, build-log parsing, and the docker CLI wrappers with a stand-in docker.

Author: Animesh Kumar Dubey

The lessons' integration tests call these wrappers against a real Docker; here a
small docker script first on PATH records every call and prints canned answers,
so what each wrapper sends and how it reads the answer is checked anywhere.
"""

import json
import os
import time
from pathlib import Path

import pytest

import dockerlib

# The stand-in: log the arguments, then answer from $DOCKER_ANSWERS/<subcommand> (a file per command),
# or for inspect from a file that lists one JSON answer per call, consumed in order.
DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>"$DOCKER_LOG"
key="$1"
[ "$1" = image ] && key="image-$2"
if [ "$key" = inspect ] && [ -s "$DOCKER_ANSWERS/inspect.queue" ]; then
  head -n 1 "$DOCKER_ANSWERS/inspect.queue"
  sed -i 1d "$DOCKER_ANSWERS/inspect.queue"
  exit 0
fi
[ -f "$DOCKER_ANSWERS/$key.err" ] && cat "$DOCKER_ANSWERS/$key.err" >&2
[ -f "$DOCKER_ANSWERS/$key" ] && cat "$DOCKER_ANSWERS/$key"
exit "$(cat "$DOCKER_ANSWERS/$key.code" 2>/dev/null || echo 0)"
"""


class Docker:
    def __init__(self, root: Path):
        self.answers = root / "answers"
        self.answers.mkdir()
        self.log = root / "docker.log"

    def answer(self, key: str, out: str = "", err: str = "", code: int = 0):
        (self.answers / key).write_text(out)
        (self.answers / f"{key}.err").write_text(err)
        (self.answers / f"{key}.code").write_text(str(code))

    def inspect_queue(self, *states: dict):
        (self.answers / "inspect.queue").write_text("".join(json.dumps([{"State": s}]) + "\n" for s in states))

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def docker(tmp_path, monkeypatch) -> Docker:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(DOCKER)
    (bin_dir / "docker").chmod(0o755)
    fake = Docker(tmp_path)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DOCKER_LOG", str(fake.log))
    monkeypatch.setenv("DOCKER_ANSWERS", str(fake.answers))
    monkeypatch.delenv("CDT_LOCAL_PROXY", raising=False)
    return fake


def test_instructions_join_lines_and_keep_heredocs(tmp_path):
    df = tmp_path / "Dockerfile"
    df.write_text("# syntax=docker/dockerfile:1\n\nFROM --platform=$BUILDPLATFORM golang:1.27 AS build\n"
                  "RUN apt-get update \\\n    # a comment inside the continuation\n    && apt-get install -y git\n"
                  "COPY <<'EOF' /entrypoint.sh\n#!/bin/sh\nexec /app\nEOF\n"
                  "from scratch\nENTRYPOINT [\"/entrypoint.sh\"]\n")
    assert dockerlib.instructions(df) == [
        ("FROM", "--platform=$BUILDPLATFORM golang:1.27 AS build"),
        ("RUN", "apt-get update && apt-get install -y git"),
        ("COPY", "<<'EOF' /entrypoint.sh\n#!/bin/sh\nexec /app"),
        ("FROM", "scratch"),
        ("ENTRYPOINT", '["/entrypoint.sh"]')]
    assert [(s["name"], s["base"], len(s["instructions"])) for s in dockerlib.stages(df)] == [
        ("build", "golang:1.27", 2), (None, "scratch", 1)]


def test_instructions_before_the_first_from_belong_to_no_stage(tmp_path):
    df = tmp_path / "Dockerfile"
    df.write_text("ARG GO=1.27\nFROM golang:${GO}\nRUN true\n")
    assert dockerlib.stages(df) == [{"name": None, "base": "golang:${GO}", "instructions": [("RUN", "true")]}]


@pytest.mark.parametrize("image,ok", [
    ("golang:1.27.5-bookworm", True),
    ("golang@sha256:" + "a" * 64, True),
    ("golang", False),
    ("golang:latest", False),
    ("golang:bookworm", False),
    ("localhost:5000/orders", False),
    ("gcr.io/distroless/static-debian12:nonroot", True),
    ("gcr.io/distroless/static:nonroot", False),
])
def test_is_exact_tag(image, ok):
    assert dockerlib.is_exact_tag(image) is ok


def test_exec_form():
    assert dockerlib.exec_form('["/app", "serve"]') and not dockerlib.exec_form("/app serve")
    assert not dockerlib.exec_form('{"a": 1}')


LOG = """\
#1 [internal] load build definition from Dockerfile
#1 DONE 0.0s
#5 [build 1/3] FROM docker.io/library/golang:1.27
#5 CACHED
#6 [build 2/3] COPY go.mod ./
#6 DONE 0.1s
#7 [build 3/3] RUN go build -o /out/app .
#7 0.512 compiling
#7 DONE 12.5s
#8 [stage-1 1/1] COPY --from=build /out/app /app
#8 DONE 0.2s
#9 [2/2] RUN true
#9 DONE 1s
#6 [build 2/3] COPY go.mod ./
"""


def test_build_steps():
    steps = dockerlib.build_steps(LOG)
    assert steps == [
        {"stage": "", "index": 2, "step": "RUN true", "cached": False, "seconds": 1.0},
        {"stage": "build", "index": 1, "step": "FROM docker.io/library/golang:1.27", "cached": True, "seconds": 0.0},
        {"stage": "build", "index": 2, "step": "COPY go.mod ./", "cached": False, "seconds": 0.1},
        {"stage": "build", "index": 3, "step": "RUN go build -o /out/app .", "cached": False, "seconds": 12.5},
        {"stage": "stage-1", "index": 1, "step": "COPY --from=build /out/app /app", "cached": False, "seconds": 0.2}]


def test_build_passes_every_option_and_returns_the_log(docker):
    docker.answer("build", out="", err="#1 DONE 0.0s\n")
    log = dockerlib.build("t:1", "ctx", dockerfile="ctx/Dockerfile.x", target="runtime",
                          build_args={"GO": "1.27"}, extra=["--no-cache"])
    assert log == "#1 DONE 0.0s\n"
    assert docker.calls() == ["build --progress=plain -t t:1 -f ctx/Dockerfile.x --target runtime "
                              "--build-arg GO=1.27 --no-cache ctx"]


def test_a_failed_build_raises_with_its_output(docker):
    docker.answer("build", err="ERROR: failed to solve", code=1)
    with pytest.raises(AssertionError, match="failed to solve"):
        dockerlib.build("t:1", "ctx")


def test_orders_image_is_built_once_per_run(docker, monkeypatch):
    monkeypatch.setattr(dockerlib, "_built", set())
    assert dockerlib.orders_image("go") == dockerlib.IMAGES["go"] == dockerlib.orders_image("go")
    calls = docker.calls()
    assert len(calls) == 1
    assert calls[0].endswith(f"-f {dockerlib.MULTI_STAGE / 'go' / 'Dockerfile'} {dockerlib.ORDERS / 'go'}")


def test_history_reads_one_json_row_per_layer(docker):
    rows = [{"CreatedBy": "COPY /app /app", "Size": "1048576", "Comment": "buildkit.dockerfile.v0"},
            {"CreatedBy": "CMD [\"/app\"]", "Size": "", "Comment": ""}]
    docker.answer("image-history", out="".join(json.dumps(r) + "\n" for r in rows) + "\n")
    assert [(r["CreatedBy"], r["Size"]) for r in dockerlib.history("t:1")] == [("COPY /app /app", 1048576),
                                                                               ('CMD ["/app"]', 0)]
    assert docker.calls() == ["image history --no-trunc --human=false --format {{json .}} t:1"]


def test_inspect_and_stop(docker):
    docker.inspect_queue({"ExitCode": 143})
    code, took = dockerlib.stop("web", 7)
    assert code == 143 and 0 <= took < 30
    assert docker.calls() == ["stop -t 7 web", "inspect web"]


def test_wait_status_records_each_change(docker, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    docker.inspect_queue({}, {"Health": {"Status": "starting"}}, {"Health": {"Status": "starting"}},
                         {"Health": {"Status": "healthy"}})
    assert dockerlib.wait_status("web", "healthy") == ["none", "starting", "healthy"]


def test_wait_status_gives_up(docker):
    docker.answer("inspect", out=json.dumps([{"State": {"Health": {"Status": "unhealthy"}}}]))
    with pytest.raises(AssertionError, match=r"web never became healthy; saw \['unhealthy'\]"):
        dockerlib.wait_status("web", "healthy", timeout=0.2)


def test_run_once_does_not_raise(docker):
    docker.answer("run", out="hello\n", code=3)
    proc = dockerlib.run_once("busybox:1.37.0", args=["-e", "A=1"], cmd=["echo", "hello"])
    assert (proc.returncode, proc.stdout) == (3, "hello\n")
    assert docker.calls() == ["run --rm -e A=1 busybox:1.37.0 echo hello"]
    dockerlib.run_once("busybox:1.37.0")
    assert docker.calls()[-1] == "run --rm busybox:1.37.0"


@pytest.mark.parametrize("value,on", [("1", True), ("true", True), ("YES", True), ("0", False), ("", False)])
def test_env_flag(monkeypatch, value, on):
    monkeypatch.setenv("CDT_FLAG", value)
    assert dockerlib.env_flag("CDT_FLAG") is on
