#!/usr/bin/env python3
"""Expands a GitHub Actions strategy.matrix into the list of jobs GitHub would start.

Author: Animesh Kumar Dubey

The rules, in GitHub's order:

1. The cross product of every key except include and exclude; the first key varies
   slowest (os: [a, b] and go: [1, 2] give a1, a2, b1, b2).
2. exclude removes every combination that matches all of an entry's keys (an entry
   may name only some keys).
3. include, one entry at a time, against the combinations left after exclude:
   the entry is added to every combination whose original matrix values it does not
   change; values added by an earlier include may be overwritten. An entry that fits
   no combination becomes a new combination of its own. New combinations are not
   matched by later entries.

    python3 matrix_expand.py workflow.yml [job]      # prints the jobs as JSON
"""

from __future__ import annotations

import hashlib
import itertools
import json
import sys
from pathlib import Path
from typing import Any

MAX_JOBS = 256  # GitHub's limit per workflow run matrix


def _matches(combo: dict, entry: dict) -> bool:
    return all(k in combo and combo[k] == v for k, v in entry.items())


def expand(matrix: dict) -> list[dict]:
    """The combinations GitHub starts for one strategy.matrix, in order."""
    if isinstance(matrix, str):
        raise ValueError("matrix is an expression (fromJSON); expand it after it is evaluated")
    axes = {k: v for k, v in matrix.items() if k not in ("include", "exclude")}
    for key, values in axes.items():
        if not isinstance(values, list) or not values:
            raise ValueError(f"matrix key {key} must be a non-empty list")
    combos = [dict(zip(axes, values)) for values in itertools.product(*axes.values())] if axes else []
    for entry in matrix.get("exclude") or []:
        unknown = set(entry) - set(axes)
        if unknown:
            raise ValueError(f"exclude names keys that are not in the matrix: {sorted(unknown)}")
        combos = [c for c in combos if not _matches(c, entry)]
    originals = [dict(c) for c in combos]          # the values include may not change
    extra: list[dict] = []
    for entry in matrix.get("include") or []:
        fitted = False
        for combo, original in zip(combos, originals):
            if all(original[k] == v for k, v in entry.items() if k in original):
                combo.update(entry)
                fitted = True
        if not fitted:
            extra.append(dict(entry))
    jobs = combos + extra
    if len(jobs) > MAX_JOBS:
        raise ValueError(f"matrix produces {len(jobs)} jobs; GitHub allows {MAX_JOBS}")
    return jobs


def job_name(template: str, combo: dict) -> str:
    """Fill ${{ matrix.x }} in a job name (only plain matrix references)."""
    import re

    return re.sub(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}", lambda m: str(combo.get(m.group(1), "")), template)


def hash_files(paths: list[Path]) -> str:
    """hashFiles(): SHA-256 of each file, then SHA-256 over those digests, in path order; '' when nothing matches."""
    files = sorted(p for p in paths if p.is_file())
    if not files:
        return ""
    outer = hashlib.sha256()
    for path in files:
        outer.update(hashlib.sha256(path.read_bytes()).digest())
    return outer.hexdigest()


def restore(key: str, restore_keys: list[str], saved: list[tuple[str, int]]) -> tuple[str | None, str]:
    """Which saved cache actions/cache restores: an exact key first, then the newest whose key starts with
    each restore key in turn. saved is (key, created_at); returns (key or None, "exact" | "partial" | "miss")."""
    for k, _ in saved:
        if k == key:
            return k, "exact"
    for prefix in restore_keys:
        hits = sorted((c for c in saved if c[0].startswith(prefix)), key=lambda c: c[1], reverse=True)
        if hits:
            return hits[0][0], "partial"
    return None, "miss"


def main(argv: list[str]) -> int:
    import yaml

    wf = yaml.safe_load(Path(argv[1]).read_text(encoding="utf-8"))
    job_id = argv[2] if len(argv) > 2 else next(iter(wf["jobs"]))
    job = wf["jobs"][job_id]
    jobs: list[Any] = expand(job["strategy"]["matrix"])
    print(json.dumps([{"name": job_name(job.get("name", job_id), c), "matrix": c} for c in jobs], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
