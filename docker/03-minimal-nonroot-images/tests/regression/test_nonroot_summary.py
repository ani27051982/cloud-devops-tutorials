"""What each runtime stage runs as and on, plus the run flags, against a golden file.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

from dockerlib import MULTI_STAGE, stages
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def summary(path: Path) -> dict:
    final = stages(path)[-1]
    ins = final["instructions"]
    return {
        "base": final["base"],
        "user": [a for k, a in ins if k == "USER"][-1],
        "entrypoint": [a for k, a in ins if k == "ENTRYPOINT"][-1],
        "runs_in_runtime_stage": sum(1 for k, _ in ins if k == "RUN"),
    }


def test_summary():
    files = {"02/go": MULTI_STAGE / "go" / "Dockerfile", "02/java": MULTI_STAGE / "java" / "Dockerfile",
             "02/python": MULTI_STAGE / "python" / "Dockerfile", "03/java": LESSON / "java" / "Dockerfile",
             "03/python": LESSON / "python" / "Dockerfile"}
    flags = [x.strip() for x in (LESSON / "hardened.flags").read_text().splitlines()
             if x.strip() and not x.startswith("#")]
    golden(__file__, "nonroot_summary.json", {"images": {k: summary(v) for k, v in files.items()}, "flags": flags})
