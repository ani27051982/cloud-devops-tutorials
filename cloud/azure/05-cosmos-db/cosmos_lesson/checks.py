"""Static checks for the container definition against the queries it must serve.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import re

LOW_CARDINALITY = {"/status", "/type", "/country", "/createdAt", "/date"}


def order_by(query: str) -> list[tuple[str, str]]:
    m = re.search(r"ORDER BY (.+)$", query, re.I)
    if not m:
        return []
    out = []
    for part in m.group(1).split(","):
        path, *direction = part.strip().split()
        out.append(("/" + path.split(".", 1)[1].replace(".", "/"),
                    "descending" if direction and direction[0].upper() == "DESC" else "ascending"))
    return out


def composite_covers(composite: list[dict], wanted: list[tuple[str, str]]) -> bool:
    """A composite index serves ORDER BY a, b in its own directions or all of them reversed."""
    have = [(c["path"], c["order"]) for c in composite]
    flip = {"ascending": "descending", "descending": "ascending"}
    return have == wanted or have == [(p, flip[o]) for p, o in wanted]


def check_container(c: dict) -> list[str]:
    out = []
    pk = c["partitionKey"]["paths"]
    if len(pk) == 1 and pk[0] in LOW_CARDINALITY:
        out.append(f"partition key {pk[0]} has few values: hot partitions and a 20 GB cap per value")
    if c["partitionKey"].get("version") != 2:
        out.append("partition key version 2 (large partition keys) for new containers")
    ip = c["indexingPolicy"]
    if ip.get("indexingMode") != "consistent":
        out.append("indexingMode consistent: lazy indexing makes queries return stale results")
    excluded = {p["path"] for p in ip.get("excludedPaths", [])}
    if "/*" in excluded and not ip.get("includedPaths"):
        out.append("everything excluded and nothing included: every query scans")
    if "/lines/*" not in excluded:
        out.append("exclude /lines/* : order lines are never filtered on and cost RUs on every write")
    for name, q in c.get("queries", {}).items():
        wanted = order_by(q)
        if len(wanted) > 1 and not any(composite_covers(ci, wanted) for ci in ip.get("compositeIndexes", [])):
            out.append(f"query '{name}': ORDER BY on {len(wanted)} properties needs a composite index")
    return out
