"""The layer plan of both Dockerfiles: which instruction writes a filesystem layer and what it depends on.

Author: Animesh Kumar Dubey

The integration test checks that `docker history` of the built image has the
same instructions in the same order as this plan.
"""

from pathlib import Path

from dockerlib import instructions
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
FILESYSTEM = {"COPY", "ADD", "RUN", "WORKDIR"}  # WORKDIR creates the folder: a small layer


def plan(path: Path) -> list[dict]:
    rows, inputs = [], []
    for keyword, args in instructions(path)[1:]:  # after FROM
        if keyword == "COPY":
            inputs.append(f"files: {' '.join(args.split()[:-1])}")
        elif keyword in ("ARG", "ENV"):
            inputs.append(f"{keyword.lower()}: {', '.join(w.split('=')[0] for w in args.split())}")
        rows.append({"instruction": f"{keyword} {args}", "writes_layer": keyword in FILESYSTEM,
                     "rebuilt_when_changed": list(inputs) if keyword in FILESYSTEM else []})
    return rows


def test_layer_plan():
    golden(__file__, "layer_plan.json", {"Dockerfile.fast": plan(LESSON / "Dockerfile.fast"),
                                         "Dockerfile.slow": plan(LESSON / "Dockerfile.slow")})
