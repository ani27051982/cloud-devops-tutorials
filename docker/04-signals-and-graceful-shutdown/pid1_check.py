#!/usr/bin/env python3
"""Say, for every stage of a Dockerfile, which process will be PID 1 and whether SIGTERM reaches the app.

Author: Animesh Kumar Dubey

    python3 docker/04-signals-and-graceful-shutdown/pid1_check.py path/to/Dockerfile

It reads the ENTRYPOINT/CMD of each stage (and an inline heredoc entrypoint
script) and applies the rules this lesson tests: exec form makes the app PID 1;
shell form is `sh -c`, which stays PID 1 when the command needs the shell
afterwards (a pipe, a subshell, a trap); with `;` or `&&` it depends on the
shell (busybox ash and dash exec the last command, so the answer is "maybe");
a script must `exec` the app on its last line; tini or dumb-init as PID 1
forwards signals. Exit code 1 when a stage would not deliver SIGTERM to the app.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "tools"), str(Path(__file__).resolve().parents[1] / "_lib")]
from dockerlib import stages  # noqa: E402

INITS = ("tini", "dumb-init", "docker-init")


def verdict(stage: dict) -> dict:
    ins = stage["instructions"]
    start = [(k, a) for k, a in ins if k in ("ENTRYPOINT", "CMD")]
    if not start:
        return {"pid1": "inherited from the base image", "sigterm_reaches_app": None}
    keyword, args = start[0] if start[0][0] == "ENTRYPOINT" else start[-1]
    try:
        argv = json.loads(args)
    except ValueError:
        argv = None
    if argv is None:  # shell form: ["/bin/sh", "-c", args]
        if re.search(r"(?<!\|)\|(?!\|)|\$\(|`|&\s*$|\btrap\b", args):
            return {"pid1": "/bin/sh -c (shell form; a pipe or subshell keeps the shell)",
                    "sigterm_reaches_app": False}
        if re.search(r"&&|\|\||;", args):
            return {"pid1": "/bin/sh -c or the last command, depending on the shell",
                    "sigterm_reaches_app": None}
        return {"pid1": "the command (busybox, dash and bash exec a lone command)", "sigterm_reaches_app": True}
    program = argv[0]
    if Path(program).name in INITS:
        return {"pid1": f"{Path(program).name} (forwards signals, reaps zombies)", "sigterm_reaches_app": True}
    scripts = [a for k, a in ins if k == "COPY" and "\n" in a and a.split("\n")[0].split()[-1] == program]
    if scripts:
        lines = [x.strip() for x in scripts[0].split("\n")[1:] if x.strip() and not x.strip().startswith("#")]
        if lines and lines[-1].startswith("exec "):
            return {"pid1": f"{program}, then the app after exec", "sigterm_reaches_app": True}
        return {"pid1": f"/bin/sh running {program} (no exec)", "sigterm_reaches_app": False}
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
