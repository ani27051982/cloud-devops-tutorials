"""Which composite index a Firestore query needs, and whether the index file has it.

Author: Animesh Kumar Dubey

Firestore indexes every field on its own (ascending, descending, array-contains)
unless a field override exempts it. Those single-field indexes serve a query on one
field, and equality-only queries on several fields (Firestore merges the indexes).
Anything else, equality on some fields plus a range or order on another, or ordering
on two fields, needs a composite index: the equality fields first (in any order), then
the order-by fields in their directions, then the range fields the query does not order by
(Firestore appends those itself, by name, in the direction of the last order-by).
The emulator runs every query without indexes, so these rules are checked here.
"""

from __future__ import annotations

EQUALITY = {"==", "in", "array-contains", "array-contains-any"}


def required(query: dict) -> dict | None:
    """The composite index a query needs, as {"collectionGroup", "queryScope", "eq", "then"} or None."""
    if query.get("get"):
        return None
    where = query.get("where", [])
    eq = sorted({w[0] for w in where if w[1] in EQUALITY})
    ranges = {w[0] for w in where if w[1] not in EQUALITY}
    then: list[tuple[str, str]] = [tuple(o) for o in query.get("orderBy", [])]
    last = then[-1][1] if then else "ASCENDING"
    then += [(f, last) for f in sorted(ranges - {f for f, _ in then})]
    fields = set(eq) | {f for f, _ in then}
    if len(fields) <= 1 or not then:
        return None  # single-field index, or equality-only (index merging)
    return {"collectionGroup": query["collection"], "queryScope": query.get("scope", "COLLECTION"),
            "eq": eq, "then": then}


def _mode(field: dict) -> str:
    return field.get("order") or field["arrayConfig"]  # an array-contains field has no direction


def covers(index: dict, need: dict) -> bool:
    if (index["collectionGroup"], index["queryScope"]) != (need["collectionGroup"], need["queryScope"]):
        return False
    fields = [(f["fieldPath"], _mode(f)) for f in index["fields"]]
    n = len(need["eq"])
    if {f for f, _ in fields[:n]} != set(need["eq"]):
        return False
    return fields[n:] == list(need["then"])


def check(index_file: dict, qs: list[dict]) -> list[str]:
    out = []
    used = set()
    exempt = {(o["collectionGroup"], o["fieldPath"]) for o in index_file.get("fieldOverrides", []) if o.get("indexes") == []}
    for q in qs:
        for w in q.get("where", []) + [[o[0]] for o in q.get("orderBy", [])]:
            if (q["collection"], w[0]) in exempt:
                out.append(f"FX001 {q['name']}: uses {w[0]}, which is exempt from indexing")
        need = required(q)
        if need is None:
            continue
        hit = [i for i, idx in enumerate(index_file["indexes"]) if covers(idx, need)]
        if not hit:
            fields = ", ".join(need["eq"] + [f"{f} {d}" for f, d in need["then"]])
            out.append(f"FX002 {q['name']}: needs a composite index on {need['collectionGroup']} ({fields})")
        used.update(hit)
    for i, idx in enumerate(index_file["indexes"]):
        if i not in used:
            fields = ", ".join(f"{f['fieldPath']} {_mode(f)}" for f in idx["fields"])
            out.append(f"FX003 index {idx['collectionGroup']} ({fields}) serves no query: it only costs writes")
    return out
