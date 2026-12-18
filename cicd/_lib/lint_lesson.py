#!/usr/bin/env python3
"""Run actionlint and the section's workflow rules on one lesson: python3 cicd/_lib/lint_lesson.py <lesson folder>.

Author: Animesh Kumar Dubey
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "tools")]

import cicdkit  # noqa: E402


def main() -> int:
    lesson = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    lint = cicdkit.actionlint_lesson(lesson)
    print(lint.stdout.strip() or f"actionlint: {len(cicdkit.lesson_workflows(lesson))} workflow(s) clean")
    for wf in cicdkit.lesson_workflows(lesson):
        # Write scopes are listed for review; the lesson's unit tests say which ones each job may have.
        for p in cicdkit.rule_problems(cicdkit.load_workflow(wf)):
            print(f"note: {wf.name}: {p}")
    return lint.returncode


if __name__ == "__main__":
    sys.exit(main())
