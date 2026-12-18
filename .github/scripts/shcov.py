#!/usr/bin/env python3
"""Line coverage for Bash scripts run by a test suite, written as LCOV.

Author: Animesh Kumar Dubey

  shcov.py run --trace shell.trace -- python -m pytest ...
      runs the command with BASH_ENV pointing at a small start-up file (and a ``bash``
      shim first on PATH that sets it again for tests that pass their own environment):
      every Bash process the tests start opens the trace file for appending and turns
      on xtrace, so each command it runs is logged with its file and line number.
      Nothing else about the scripts changes; POSIX ``sh`` (dash) is not traced, so
      run such scripts with bash in the tests that measure them.
  shcov.py lcov --trace shell.trace --out shell.info script.sh ...
      reads the trace and writes LCOV for the scripts named. A script's statements are
      its logical lines (continuations, multi-line strings and heredocs joined); lines
      that only close or open a block (then, else, fi, do, done, esac, ;;, braces,
      function headers, case patterns) and comments are not statements. A statement is
      covered when the trace shows any of its lines.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MARK = "|shcov|"
STARTUP = r"""if [ -n "${SHCOV_TRACE:-}" ]; then
  exec {__shcov_fd}>>"$SHCOV_TRACE"
  BASH_XTRACEFD=$__shcov_fd
  PS4="+|shcov|$PWD|"'${BASH_SOURCE[0]:-}|${LINENO}| '
  set -x
fi
"""
STRUCTURAL = re.compile(r"^(then|else|fi|do|done|esac|;;|\{|\}|\(|\))(\s*(;|[<>].*|\|.*))?$")
FUNC_HEADER = re.compile(r"^(function\s+)?[A-Za-z_][A-Za-z0-9_]*\s*\(\)\s*\{?\s*$")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def run(args: argparse.Namespace) -> int:
    trace = Path(args.trace).resolve()
    trace.parent.mkdir(parents=True, exist_ok=True)
    real_bash = shutil.which("bash")
    with tempfile.TemporaryDirectory(prefix="shcov-") as tmp:
        startup = Path(tmp, "startup.sh")
        startup.write_text(STARTUP)
        # A ``bash`` first on PATH that sets the two variables itself, for tests that start
        # scripts with an environment of their own (e.g. only PATH): `bash x.sh` and
        # `#!/usr/bin/env bash` scripts both resolve to it.
        shim = Path(tmp, "bin", "bash")
        shim.parent.mkdir()
        shim.write_text(f'#!/bin/sh\nBASH_ENV="{startup}" SHCOV_TRACE="{trace}" exec "{real_bash}" "$@"\n')
        shim.chmod(0o755)
        env = {**os.environ, "BASH_ENV": str(startup), "SHCOV_TRACE": str(trace),
               "PATH": f"{shim.parent}{os.pathsep}{os.environ.get('PATH', '')}"}
        return subprocess.call(args.command, env=env)


def hits(trace: Path) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    if not trace.exists():
        return out
    for line in trace.read_text(errors="replace").splitlines():
        at = line.find(MARK)
        if at < 0 or not line[:at].strip("+") == "":
            continue
        parts = line[at + len(MARK):].split("|", 3)
        if len(parts) < 3 or not parts[2].isdigit() or not parts[1]:
            continue
        cwd, src, lineno = parts[0], parts[1], int(parts[2])
        path = os.path.realpath(os.path.join(cwd, src))
        out.setdefault(path, set()).add(lineno)
    return out


def _scan(text: str, stack: list[str]) -> None:
    """Advance the open quotes and $( ) nesting (a stack) over one physical line."""
    i, n = 0, len(text)
    while i < n:
        c, top = text[i], stack[-1] if stack else ""
        if top == "'":
            if c == "'":
                stack.pop()
        elif c == "\\":
            i += 1
        elif top == '"':
            if c == '"':
                stack.pop()
            elif text.startswith("$(", i):
                stack.append("$(")
                i += 1
        elif c in "'\"":
            stack.append(c)
        elif c == "#" and (i == 0 or text[i - 1] in " \t;|&("):
            return  # a comment runs to the end of the line
        elif text.startswith("$(", i):
            stack.append("$(")
            i += 1
        elif c == "(" and top in ("$(", "("):
            stack.append("(")
        elif c == ")" and top in ("$(", "("):
            stack.pop()
        i += 1


def statements(lines: list[str]) -> list[tuple[int, int]]:
    """(first, last) line numbers, 1-based, of each statement in a script."""
    out: list[tuple[int, int]] = []
    i, case_depth = 0, 0
    while i < len(lines):
        first, stack, heredocs = i, [], []
        while True:
            text = lines[i]
            _scan(text, stack)
            if not stack:
                heredocs += [m.group(2) for m in HEREDOC.finditer(text) if "<<<" not in text[max(0, m.start() - 1):m.end()]]
            cont = (stack or text.rstrip().endswith(("\\", "|", "&&", "||"))) and i + 1 < len(lines)
            if not cont:
                break
            i += 1
        for tag in heredocs:  # the body belongs to the statement that opened it
            while i + 1 < len(lines) and lines[i + 1].strip() != tag:
                i += 1
            i = min(i + 1, len(lines) - 1)
        last = i
        i += 1
        code = lines[first].split(" #")[0].strip() if not lines[first].lstrip().startswith("#") else ""
        if not code or (first == 0 and code.startswith("#!")):
            continue
        if re.match(r"^case\b.*\bin$", code):
            case_depth += 1
        elif code == "esac":
            case_depth -= 1
        if case_depth and re.match(r"^\(?[^\s()]+(\s*\|\s*[^\s()]+)*\)", code) and not code.startswith(("$(", "((")):
            code = re.sub(r"^\(?[^\s()]+(\s*\|\s*[^\s()]+)*\)\s*", "", code)  # a case pattern
        code = re.sub(r"\s*;;\s*$", "", code).strip()
        if not code or STRUCTURAL.match(code) or FUNC_HEADER.match(code):
            continue
        out.append((first + 1, last + 1))
    return out


def lcov(args: argparse.Namespace) -> int:
    seen = hits(Path(args.trace))
    records, total, covered = [], 0, 0
    for script in args.scripts:
        path = os.path.realpath(script)
        executed = seen.get(path, set())
        lines = Path(path).read_text().splitlines()
        records.append(f"SF:{script}")
        missed = []
        stmts = statements(lines)
        for first, last in stmts:
            hit = any(first <= n <= last for n in executed)
            records.append(f"DA:{first},{1 if hit else 0}")
            if not hit:
                missed.append(str(first) if first == last else f"{first}-{last}")
        lh = len(stmts) - len(missed)
        records += [f"LF:{len(stmts)}", f"LH:{lh}", "end_of_record"]
        total, covered = total + len(stmts), covered + lh
        print(f"{script}: {lh}/{len(stmts)} statements" + (f", not run: {', '.join(missed)}" if missed else ""))
    Path(args.out).write_text("\n".join(records) + "\n")
    print(f"total: {covered}/{total} statements")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--trace", required=True)
    r.add_argument("command", nargs=argparse.REMAINDER)
    c = sub.add_parser("lcov")
    c.add_argument("--trace", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("scripts", nargs="+")
    args = p.parse_args(argv)
    if args.cmd == "run":
        if args.command[:1] == ["--"]:
            args.command = args.command[1:]
        return run(args)
    return lcov(args)


if __name__ == "__main__":
    sys.exit(main())
