"""Every base and service image used across the docker/ section, as Docker would resolve it.

Author: Animesh Kumar Dubey

The golden file is the section's image inventory: a new base image, a changed
tag or a newly digest-pinned reference shows up as a diff in review.
"""

import sys
from pathlib import Path

from testkit import golden

LESSON = Path(__file__).resolve().parents[2]
SECTION = LESSON.parent
sys.path.insert(0, str(LESSON))
import pin  # noqa: E402


def inventory() -> dict:
    out: dict[str, dict] = {}
    for f in sorted(SECTION.rglob("*")):
        if not f.is_file() or "golden" in f.parts or "tests" in f.parts:
            continue
        if not (f.name.startswith("Dockerfile") or f.suffix in (".yaml", ".yml")) or "docs" in f.parts:
            continue
        for ref in pin.find_refs(f.read_text()):
            r = pin.parse_ref(ref)
            key = f"{r['registry']}/{r['repository']}:{r['tag']}"
            entry = out.setdefault(key, {"tag_only": [], "tag_and_digest": []})
            group = entry["tag_and_digest" if r["digest"] else "tag_only"]
            rel = str(f.relative_to(SECTION))
            if rel not in group:
                group.append(rel)
    return out


def test_section_image_inventory():
    inv = inventory()
    assert all(r.count(":") >= 1 and not r.endswith(":latest") for r in inv), "no implicit :latest anywhere"
    golden(__file__, "image_inventory.json", inv)
