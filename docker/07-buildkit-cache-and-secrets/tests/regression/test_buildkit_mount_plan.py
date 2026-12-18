"""Every RUN --mount and every place a build value reaches the image, for the three Dockerfiles of this lesson.

Author: Animesh Kumar Dubey

A change that adds a mount, drops one, or lets a value into ENV/ARG shows up here as a diff.
"""

import re
from pathlib import Path

from dockerlib import stages
from testkit import golden

LESSON = Path(__file__).resolve().parents[2]


def plan(name: str) -> list[dict]:
    out = []
    for st in stages(LESSON / name):
        for kind, args in st["instructions"]:
            mounts = sorted(re.findall(r"--mount=(\S+)", args))
            if mounts or kind in ("ARG", "ENV"):
                out.append({"stage": st["name"], "instruction": kind,
                            "mounts": mounts, "names": sorted(re.findall(r"(?:^|\s)([A-Z_]+)(?==|$|\s)", args))
                            if kind in ("ARG", "ENV") else []})
    return out


def test_mount_plan():
    golden(__file__, "mount_plan.json",
           {name: plan(name) for name in ("Dockerfile", "Dockerfile.leaky", "Dockerfile.multiarch")})
