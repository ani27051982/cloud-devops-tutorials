#!/usr/bin/env python3
"""Coverage gate: total statement coverage from a Go cover profile, compared with a threshold.

Author: Animesh Kumar Dubey

Called by workflows/reusable-go-ci.yml (step gate). Prints one line, writes
coverage=<percent> to $GITHUB_OUTPUT, and exits 1 below the threshold.

A profile line is  file.go:startLine.startCol,endLine.endCol numStatements hitCount
after a "mode:" header. A block listed more than once (several test binaries
covering one package) counts as covered if any line has a hit; this is how
`go tool cover -func` totals it.

    coverage_gate.py coverage.out --threshold 60
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

LINE = re.compile(r"^(?P<block>\S+:\d+\.\d+,\d+\.\d+) (?P<stmts>\d+) (?P<count>\d+)$")


def total_coverage(profile: str) -> float:
    """Percent of statements covered, not rounded: 59.96 must not pass a threshold of 60."""
    lines = profile.splitlines()
    if not lines or not lines[0].startswith("mode: "):
        raise ValueError("not a Go cover profile: the first line must be 'mode: set|count|atomic'")
    blocks: dict[str, tuple[int, bool]] = {}
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        m = LINE.match(line)
        if not m:
            raise ValueError(f"line {number} is not a cover profile block: {line!r}")
        stmts, hit = int(m["stmts"]), int(m["count"]) > 0
        old = blocks.get(m["block"])
        blocks[m["block"]] = (stmts, hit or (old[1] if old else False))
    total = sum(s for s, _ in blocks.values())
    if total == 0:
        raise ValueError("the profile has no statements (no Go files were tested)")
    covered = sum(s for s, hit in blocks.values() if hit)
    return 100.0 * covered / total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("profile", type=Path)
    parser.add_argument("--threshold", type=float, required=True, help="minimum total coverage, 0-100")
    args = parser.parse_args(argv)
    if not 0 <= args.threshold <= 100:
        print(f"coverage gate: threshold {args.threshold} is not between 0 and 100", file=sys.stderr)
        return 2
    try:
        coverage = total_coverage(args.profile.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        print(f"coverage gate: {err}", file=sys.stderr)
        return 2
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"coverage={coverage:.1f}\n")
    threshold = f"{args.threshold:g}"
    if coverage < args.threshold:
        # One decimal like go tool cover, more when that would read as "60.0% is below 60%".
        digits = 1
        while float(f"{coverage:.{digits}f}") >= args.threshold:
            digits += 1
        print(f"coverage {coverage:.{digits}f}% is below the threshold of {threshold}%", file=sys.stderr)
        return 1
    print(f"coverage {coverage:.1f}% meets the threshold of {threshold}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
