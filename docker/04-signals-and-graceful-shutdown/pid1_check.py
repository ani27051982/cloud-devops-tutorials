#!/usr/bin/env python3
"""Say, for every stage of a Dockerfile, which process will be PID 1 and whether SIGTERM reaches the app.

Author: Animesh Kumar Dubey

    python3 docker/04-signals-and-graceful-shutdown/pid1_check.py path/to/Dockerfile

It reads the ENTRYPOINT/CMD of each stage (and an inline heredoc entrypoint
script) and applies the rules this lesson tests: exec form makes the app PID 1;
shell form is `sh -c` (also when written as ["sh", "-c", "..."]), which stays
PID 1 when it still has work after starting the app (a pipe, a trap, a &) and
is replaced when the last command starts with `exec`. Anything else in shell
form is "maybe", because it depends on the shell: busybox ash and bash exec the
last command of the line, dash (/bin/sh on Debian and Ubuntu) does not, not
even when the line is a single command. A script must `exec` the app on its
last line ("maybe" when its text is not in the Dockerfile); tini or dumb-init
as PID 1 forwards signals. Exit code 1 when a stage would not deliver SIGTERM
to the app.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "tools"), str(Path(__file__).resolve().parents[1] / "_lib")]
from dockerlib import exec_form, stages  # noqa: E402

INITS = ("tini", "dumb-init", "docker-init")
SHELLS = ("sh", "ash", "dash", "bash")
BACKGROUND = r"(?<![&>])&(?![&>])"  # a lone &, not && and not the & of 2>&1 or &>file


def shell_verdict(line: str) -> dict:
    """PID 1 of `sh -c line`."""
    stays = {"pid1": "/bin/sh -c (a pipe, a trap or & keeps the shell)", "sigterm_reaches_app": False}
    line = re.sub(r"\$\([^()]*\)", "", line)  # a command substitution is over before the command starts
    if re.search(rf"{BACKGROUND}\s*$", line):
        return stays
    last = [part.strip() for part in re.split(rf"&&|;|\n|{BACKGROUND}", line) if part.strip()][-1:]
    if last and re.search(r"(?<!\|)\|(?!\|)", last[0]):
        return stays
    if last and last[0].startswith("exec ") and "||" not in line:
        return {"pid1": "the command after exec", "sigterm_reaches_app": True}
    if re.search(r"\btrap\b", line) or (last == ["wait"] and re.search(BACKGROUND, line)):
        return stays
    return {"pid1": "/bin/sh -c or the last command, depending on the shell", "sigterm_reaches_app": None}


def script_verdict(script: str, instructions: list[tuple[str, str]]) -> dict | None:
    """PID 1 of an entrypoint script written as a heredoc in the same stage; None when there is none."""
    texts = [a for k, a in instructions if k == "COPY" and "\n" in a and a.split("\n")[0].split()[-1] == script]
    if not texts:
        return None
    lines = [x.strip() for x in texts[-1].split("\n")[1:] if x.strip() and not x.strip().startswith("#")]
    if lines and lines[-1].startswith("exec "):
        return {"pid1": f"{script}, then the app after exec", "sigterm_reaches_app": True}
    return {"pid1": f"/bin/sh running {script} (no exec)", "sigterm_reaches_app": False}


def verdict(stage: dict) -> dict:
    ins = stage["instructions"]
    # Docker uses the last ENTRYPOINT (CMD is then only its arguments), or else the last CMD.
    start = [a for k, a in ins if k == "ENTRYPOINT"] or [a for k, a in ins if k == "CMD"]
    if not start:
        return {"pid1": "inherited from the base image", "sigterm_reaches_app": None}
    try:
        argv = json.loads(start[-1])
    except ValueError:
        return shell_verdict(start[-1])
    if any(k == "ENTRYPOINT" for k, _ in ins):  # an exec-form CMD is appended to it
        argv += [x for a in [a for k, a in ins if k == "CMD"][-1:] if exec_form(a) for x in json.loads(a)]
    program = argv[0]
    if Path(program).name in INITS:
        return {"pid1": f"{Path(program).name} (forwards signals, reaps zombies)", "sigterm_reaches_app": True}
    if Path(program).name in SHELLS and len(argv) > 1:
        if re.fullmatch(r"-[a-z]*c", argv[1]) and len(argv) > 2:
            return shell_verdict(argv[2])
        program = argv[1]
    known = script_verdict(program, ins)
    if known:
        return known
    if program != argv[0] or program.endswith(".sh"):
        return {"pid1": f"{program}: a script not in this file; only exec on its last line hands over PID 1",
                "sigterm_reaches_app": None}
    return {"pid1": program + " (exec form)", "sigterm_reaches_app": True}


def check(path: Path | str) -> dict[str, dict]:
    return {s["name"] or f"stage{i}": verdict(s) for i, s in enumerate(stages(path))
            if any(k in ("ENTRYPOINT", "CMD") for k, _ in s["instructions"])}


def main(argv: list[str]) -> int:
    bad = 0
    for path in argv or ["Dockerfile"]:
        for stage, v in check(path).items():
            ok = v["sigterm_reaches_app"]
            bad += ok is False
            answer = {True: "yes", False: "NO", None: "maybe"}[ok]
            print(f"{path}:{stage}: PID 1 = {v['pid1']}; SIGTERM reaches the app: {answer}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
