"""The stage graph of each Dockerfile (stages, bases, what is copied between them) against a golden file.

Author: Animesh Kumar Dubey
"""

from pathlib import Path

from dockerlib import stages
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def graph(path: Path) -> list[dict]:
    out = []
    for s in stages(path):
        out.append({
            "stage": s["name"],
            "base": s["base"],
            "copies_from": sorted({a.split()[0].removeprefix("--from=") for k, a in s["instructions"]
                                   if k == "COPY" and a.startswith("--from=")}),
            "instructions": [k for k, _ in s["instructions"]],
        })
    return out


def test_stage_graph():
    actual = {f"{lang}/{name}": graph(LESSON / lang / name)
              for lang, name in [("go", "Dockerfile"), ("go", "Dockerfile.single-stage"),
                                 ("java", "Dockerfile"), ("python", "Dockerfile")]}
    golden(__file__, "stage_graph.json", actual)
