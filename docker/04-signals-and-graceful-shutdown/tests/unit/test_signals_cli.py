"""pid1_check.py as a program: one line per stage, exit 1 when a stage keeps SIGTERM from the app.

Author: Animesh Kumar Dubey
"""

import runpy
import sys
from pathlib import Path

import pytest

LESSON = Path(__file__).resolve().parents[2]
SCRIPT = LESSON / "pid1_check.py"


def run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *map(str, argv)])
    with pytest.raises(SystemExit) as done:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    return done.value.code


def test_a_stage_without_entrypoint_or_cmd_inherits_pid1():
    sys.path.insert(0, str(LESSON))
    import pid1_check

    assert pid1_check.verdict({"name": "x", "instructions": [("RUN", "true")]}) == {
        "pid1": "inherited from the base image", "sigterm_reaches_app": None}


def test_every_stage_is_reported(tmp_path, monkeypatch, capsys):
    df = tmp_path / "Dockerfile"
    df.write_text("FROM busybox:1.37.0 AS good\nCMD [\"/app\"]\n"
                  "FROM busybox:1.37.0 AS piped\nCMD /app | tee /log\n"
                  "FROM busybox:1.37.0 AS chained\nCMD cd /srv && ./app\n"
                  "FROM busybox:1.37.0\nRUN true\n")
    assert run(monkeypatch, df) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"{df}:good: PID 1 = /app (exec form); SIGTERM reaches the app: yes",
        f"{df}:piped: PID 1 = /bin/sh -c (shell form; a pipe or subshell keeps the shell); SIGTERM reaches the app: NO",
        f"{df}:chained: PID 1 = /bin/sh -c or the last command, depending on the shell; SIGTERM reaches the app: maybe"]


def test_a_good_dockerfile_exits_zero(tmp_path, monkeypatch, capsys):
    df = tmp_path / "Dockerfile"
    df.write_text("FROM busybox:1.37.0\nENTRYPOINT [\"/sbin/tini\", \"--\"]\nCMD [\"/app\"]\n")
    assert run(monkeypatch, df) == 0
    assert capsys.readouterr().out == f"{df}:stage0: PID 1 = tini (forwards signals, reaps zombies); SIGTERM reaches the app: yes\n"


def test_the_default_is_the_dockerfile_here(tmp_path, monkeypatch, capsys):
    (tmp_path / "Dockerfile").write_text("FROM busybox:1.37.0\nCMD exec /app\n")
    monkeypatch.chdir(tmp_path)
    assert run(monkeypatch) == 0
    assert capsys.readouterr().out.startswith("Dockerfile:stage0: PID 1 = the command")


def test_the_lesson_dockerfile(monkeypatch, capsys):
    code = run(monkeypatch, LESSON / "Dockerfile")
    out = capsys.readouterr().out.splitlines()
    assert out and all(": PID 1 = " in line for line in out)
    assert code == (1 if any(line.endswith("reaches the app: NO") for line in out) else 0)
