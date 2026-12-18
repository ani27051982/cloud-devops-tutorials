"""Checks every provider folder in cloud/ runs on itself: files, READMEs, pins, workflow images.

Author: Animesh Kumar Dubey

Each provider has a small ``tests/unit/test_<provider>_section.py`` that calls these, so a
lesson cannot lose its README parts, a requirement cannot float, and the workflow cannot
start an emulator tag other than the one the local fixtures use.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

CLOUD = Path(__file__).resolve().parents[1]
ROOT = CLOUD.parent
AUTHOR = "Author: Animesh Kumar Dubey"

README_PARTS = (
    "## The problem",
    "## When to use it and when not to",
    "## Requirements",
    "## How it works",
    "## Run it",
    "## What the tests prove",
    "## Failure modes",
    "## Real-world notes",
)
LESSON_FILES = ("README.md", "Makefile", "docs/architecture.yaml", "docs/architecture.png", "docs/architecture.svg")
COMMENTED = {".py", ".yaml", ".yml", ".go", ".sh", ".toml", ".tf", ".bicep"}
TEXT_SKIP = {".json", ".png", ".svg", ".mod", ".sum", ".txt"}


def lessons(provider: str) -> list[Path]:
    return sorted(p for p in (CLOUD / provider).glob("[0-9][0-9]-*") if p.is_dir())


def lesson_problems(lesson: Path) -> list[str]:
    out = [f"{lesson.name}: missing {f}" for f in LESSON_FILES if not (lesson / f).exists()]
    readme = lesson / "README.md"
    if readme.exists():
        text = readme.read_text()
        if AUTHOR not in text.split("\n## ")[0]:
            out.append(f"{lesson.name}: README has no author line under the title")
        last = -1
        for part in README_PARTS:
            at = text.find("\n" + part + "\n")
            if at < 0:
                out.append(f"{lesson.name}: README lacks '{part}'")
            elif at < last:
                out.append(f"{lesson.name}: README part '{part}' is out of order")
            last = max(last, at)
        if "```mermaid" not in text or "](docs/architecture.png)" not in text:
            out.append(f"{lesson.name}: README needs the PNG and a Mermaid diagram")
        for target in re.findall(r"\]\((\.\.?/[^)#\s]+)", text):
            if not (lesson / target).resolve().exists():
                out.append(f"{lesson.name}: README links to missing {target}")
    for tests in ("unit", "regression", "integration"):
        if not list((lesson / "tests" / tests).glob("test_*.py")):
            out.append(f"{lesson.name}: no tests/{tests}/test_*.py")
    return out


def header_problems(folder: Path) -> list[str]:
    """Every commentable file names its author in the first lines."""
    out = []
    for f in sorted(folder.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts or ".pytest_cache" in f.parts or "golden" in f.parts:
            continue
        if f.suffix in COMMENTED or f.name in ("Makefile", "Dockerfile"):
            head = "\n".join(f.read_text(errors="replace").splitlines()[:8])
            if AUTHOR not in head:
                out.append(str(f.relative_to(ROOT)))
    return out


def requirement_problems(path: Path) -> list[str]:
    out = []
    for line in path.read_text().splitlines():
        line = line.split("#")[0].strip()
        if line and not re.fullmatch(r"[A-Za-z0-9_.\-\[\]]+==[0-9][0-9A-Za-z.\-]*", line):
            out.append(f"{path.name}: '{line}' is not an exact pin")
    return out


def workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())


def workflow_images(name: str) -> set[str]:
    """Every image a workflow names: job services and literal image references in run steps."""
    text = (ROOT / ".github" / "workflows" / name).read_text()
    found = set(re.findall(r"\b((?:[a-z0-9.\-]+/)+[a-z0-9.\-]+:[A-Za-z0-9._\-]+)", text))
    return {i for i in found if not i.startswith(("actions/", "docker/"))}
