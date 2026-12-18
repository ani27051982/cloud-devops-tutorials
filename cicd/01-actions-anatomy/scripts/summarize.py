#!/usr/bin/env python3
"""Turns the needs context of the summary job into a Markdown table; exits 1 if any job failed.

Author: Animesh Kumar Dubey

Called by workflows/ci.yml (job summary, `if: always()`) with NEEDS='${{ toJSON(needs) }}'.
A skipped job is not a failure (build is skipped on pull requests); failure and
cancelled are.
"""

from __future__ import annotations

import json
import os
import sys

ICON = {"success": "ok", "skipped": "skipped", "failure": "FAILED", "cancelled": "CANCELLED"}


def summarize(needs: dict) -> tuple[str, int]:
    lines = ["| Job | Result | Outputs |", "|---|---|---|"]
    bad = 0
    for job in sorted(needs):
        result = needs[job].get("result", "unknown")
        outputs = ", ".join(f"{k}={v}" for k, v in sorted((needs[job].get("outputs") or {}).items()))
        lines.append(f"| {job} | {ICON.get(result, result)} | {outputs or '-'} |")
        bad += result in ("failure", "cancelled")
    return "\n".join(lines) + "\n", (1 if bad else 0)


def main() -> int:
    table, code = summarize(json.loads(os.environ["NEEDS"]))
    sys.stdout.write(table)
    return code


if __name__ == "__main__":
    sys.exit(main())
