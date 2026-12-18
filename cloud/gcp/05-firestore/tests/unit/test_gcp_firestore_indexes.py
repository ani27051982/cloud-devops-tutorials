"""Unit: which queries need composite indexes, whether the index file covers them, and the status rules.

Author: Animesh Kumar Dubey
"""

import pytest

from firestore_lesson import index_file, queries
from firestore_lesson.indexes import check, covers, required
from firestore_lesson.repo import TRANSITIONS

Q = {q["name"]: q for q in queries()}


def q(where=(), order=(), collection="orders"):
    return {"name": "q", "collection": collection, "where": [list(w) for w in where], "orderBy": [list(o) for o in order]}


def test_lesson_index_file_covers_every_query_and_nothing_else():
    assert check(index_file(), queries()) == []


@pytest.mark.parametrize("query", [
    q(),                                                                  # whole collection
    q(where=[("status", "==", "s")]),                                     # one equality
    q(where=[("customerId", "==", "c"), ("status", "==", "s")]),          # equalities merge
    q(where=[("createdAt", ">=", "t")], order=[("createdAt", "ASCENDING")]),  # one field
    q(order=[("createdAt", "DESCENDING")]),
])
def test_single_field_indexes_are_enough(query):
    assert required(query) is None


def test_equality_plus_order_needs_a_composite():
    need = required(q(where=[("status", "==", "s")], order=[("createdAt", "DESCENDING")]))
    assert need["eq"] == ["status"] and need["then"] == [("createdAt", "DESCENDING")]


def test_range_field_comes_first_when_ordering_by_another():
    need = required(q(where=[("totalCents", ">", 0)], order=[("createdAt", "DESCENDING")]))
    assert need["then"] == [("totalCents", "ASCENDING"), ("createdAt", "DESCENDING")]


def test_two_range_fields_are_refused():
    with pytest.raises(ValueError):
        required(q(where=[("totalCents", ">", 0), ("createdAt", ">", "t")]))


def test_direction_and_scope_must_match():
    need = required(Q["a customer's orders, newest first"])
    asc = {"collectionGroup": "orders", "queryScope": "COLLECTION",
           "fields": [{"fieldPath": "customerId", "order": "ASCENDING"}, {"fieldPath": "createdAt", "order": "ASCENDING"}]}
    assert not covers(asc, need)
    outbox = required(Q["unpublished outbox events, oldest first"])
    collection_scoped = {"collectionGroup": "outbox", "queryScope": "COLLECTION",
                         "fields": [{"fieldPath": "published", "order": "ASCENDING"}, {"fieldPath": "createdAt", "order": "ASCENDING"}]}
    assert not covers(collection_scoped, outbox)


def test_equality_fields_in_any_order():
    need = required(Q["a customer's paid orders, largest first"])
    idx = {"collectionGroup": "orders", "queryScope": "COLLECTION",
           "fields": [{"fieldPath": "status", "order": "ASCENDING"}, {"fieldPath": "customerId", "order": "ASCENDING"},
                      {"fieldPath": "totalCents", "order": "DESCENDING"}]}
    assert covers(idx, need)


def test_first_draft_index_file():
    codes = sorted(p.split()[0] for p in check(index_file("first-draft.indexes"), queries()))
    assert codes == ["FX001", "FX001", "FX001", "FX002", "FX002", "FX002", "FX002", "FX003", "FX003", "FX003"]


def test_transitions_end_in_final_states():
    final = {s for s, nxt in TRANSITIONS.items() if not nxt}
    assert final == {"SHIPPED", "CANCELLED", "REFUNDED"}
    assert all(t in TRANSITIONS for nxt in TRANSITIONS.values() for t in nxt)
