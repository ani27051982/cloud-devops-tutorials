"""Regression test for the values-schema lesson: the exact error lines for every bad case, as one golden file.

Author: Animesh Kumar Dubey

A Helm or schema-library upgrade that changes the wording shows up here as a
diff, before a CI job that greps for the old message silently stops matching.
Sibling errors at the same depth come out in random order (the validator walks a
Go map), so each run of equally indented lines is sorted before the comparison.
"""

from pathlib import Path

import helmkit
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
CHART = LESSON / "chart" / "orders"


def stable(lines: list[str]) -> list[str]:
    out, run = [], []
    for line in lines + [None]:
        if run and (line is None or len(line) - len(line.lstrip()) != len(run[0]) - len(run[0].lstrip())):
            out += sorted(run)
            run = []
        if line is not None:
            run.append(line)
    return out


def test_error_messages():
    result = {}
    for case in sorted((LESSON / "cases" / "bad").glob("*.yaml")):
        err = helmkit.template(CHART, values=[case], check=False).stderr
        result[case.stem] = stable([line.rstrip() for line in err.splitlines() if line.lstrip().startswith("- at ")])
    golden(__file__, "schema-errors.json", result)
