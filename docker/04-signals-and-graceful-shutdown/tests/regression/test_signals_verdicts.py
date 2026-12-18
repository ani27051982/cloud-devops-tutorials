"""pid1_check.py's verdict for every stage in the docker/ section, against a golden file.

Author: Animesh Kumar Dubey

A new Dockerfile anywhere in the section shows up here; one whose app would not
get SIGTERM shows up as "sigterm_reaches_app": false in the diff.
"""

import importlib.util
from pathlib import Path

from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
SECTION = LESSON.parent
spec = importlib.util.spec_from_file_location("pid1_check", LESSON / "pid1_check.py")
pid1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pid1)


def test_verdicts():
    files = sorted(p for p in SECTION.rglob("Dockerfile*") if "tests" not in p.parts)
    golden(__file__, "pid1_verdicts.json", {str(p.relative_to(SECTION)): pid1.check(p) for p in files})
