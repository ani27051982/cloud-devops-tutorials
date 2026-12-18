"""Unit: repo.py against an in-memory stand-in for Firestore (no emulator).

Author: Animesh Kumar Dubey

The stand-in keeps documents by path and applies a transaction's writes only when its
function returns (an exception leaves nothing behind), like Firestore. It resolves
``Increment`` and ``SERVER_TIMESTAMP``, refuses ``create`` on an existing document and
``update`` on a missing one, and answers queries with their filter, order, limit and
cursor. The emulator tests run the same repository against Firestore's own engine.
"""

from datetime import datetime, timedelta, timezone

import pytest
from google.api_core import exceptions as gexc
from google.cloud import firestore
from google.cloud.firestore_v1 import transforms

from firestore_lesson import repo as repo_module
from firestore_lesson.repo import Conflict, OrdersRepo

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


class Snap:
    def __init__(self, ref, data):
        self.reference, self.id, self._data = ref, ref.id, data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return dict(self._data)

    def get(self, field):
        return self._data[field]


class DocRef:
    def __init__(self, db, path):
        self.db, self.path, self.id = db, path, path.rsplit("/", 1)[-1]

    def get(self, transaction=None):
        data = self.db.docs.get(self.path)
        return Snap(self, None if data is None else dict(data))

    def collection(self, name):
        return Collection(self.db, f"{self.path}/{name}")


class Query:
    def __init__(self, db, match, filters=(), order=None, size=None, after=None):
        self.db, self.match, self.filters, self.order, self.size, self.after = db, match, filters, order, size, after

    def _with(self, **kw):
        return Query(**{"db": self.db, "match": self.match, "filters": self.filters, "order": self.order,
                        "size": self.size, "after": self.after, **kw})

    def where(self, filter):  # noqa: A002 (Firestore's keyword)
        assert filter.op_string == "=="
        return self._with(filters=(*self.filters, (filter.field_path, filter.value)))

    def order_by(self, field, direction=firestore.Query.ASCENDING):
        return self._with(order=(field, direction == firestore.Query.DESCENDING))

    def limit(self, n):
        return self._with(size=n)

    def start_after(self, snap):
        return self._with(after=snap.id)

    def stream(self):
        snaps = [Snap(DocRef(self.db, p), d) for p, d in self.db.docs.items()
                 if self.match(p) and all(d.get(f) == v for f, v in self.filters)]
        field, desc = self.order
        snaps.sort(key=lambda s: s.get(field), reverse=desc)
        if self.after:
            snaps = snaps[[s.id for s in snaps].index(self.after) + 1:]
        return iter(snaps[:self.size])


class Collection(Query):
    def __init__(self, db, path):
        super().__init__(db, lambda p: p.rsplit("/", 1)[0] == path)
        self.path = path

    def document(self, doc_id):
        return DocRef(self.db, f"{self.path}/{doc_id}")


class Writes:
    """A transaction or a batch: writes are queued and applied together at commit."""

    def __init__(self, db):
        self.db, self.ops, self.commits = db, [], 0

    def create(self, ref, data):
        self.ops.append(("create", ref, data))

    def set(self, ref, data, merge=False):
        assert merge
        self.ops.append(("set", ref, data))

    def update(self, ref, data):
        self.ops.append(("update", ref, data))

    def commit(self):
        self.commits += 1
        self.db.batches.append(len(self.ops))
        for op, ref, data in self.ops:
            cur = self.db.docs.get(ref.path)
            if op == "create" and cur is not None:
                raise gexc.AlreadyExists(ref.path)
            if op == "update" and cur is None:
                raise gexc.NotFound(ref.path)
            doc = {} if op == "create" or cur is None else dict(cur)
            for key, value in data.items():
                *parents, leaf = key.split(".")
                target = doc
                for p in parents:
                    target = target.setdefault(p, {})
                if isinstance(value, transforms.Increment):
                    value = target.get(leaf, 0) + value.value
                elif value is firestore.SERVER_TIMESTAMP:
                    value = T0
                target[leaf] = value
            self.db.docs[ref.path] = doc
        self.ops = []


class FakeDB:
    def __init__(self):
        self.docs, self.batches, self.attempts = {}, [], []

    def collection(self, name):
        return Collection(self, name)

    def collection_group(self, name):
        return Query(self, lambda p: p.split("/")[-2] == name)

    def transaction(self, max_attempts=5):
        self.attempts.append(max_attempts)
        return Writes(self)

    def batch(self):
        return Writes(self)


@pytest.fixture
def repo(monkeypatch):
    def transactional(fn):
        def run(tx):
            result = fn(tx)
            tx.commit()
            return result
        return run

    monkeypatch.setattr(firestore, "transactional", transactional)
    return OrdersRepo(FakeDB(), prefix="t_")


def order(oid, customer="c-1", minutes=0):
    return {"id": oid, "customerId": customer, "totalCents": 1000, "lines": [{"sku": "A-1", "qty": 1}],
            "createdAt": T0 + timedelta(minutes=minutes)}


def test_place_writes_order_event_and_counter_together(repo):
    repo.place(order("o-1"))
    docs = repo.db.docs
    assert docs["t_orders/o-1"]["status"] == "NEW"
    event = docs["t_orders/o-1/t_outbox/o-1-created"]
    assert event["type"] == "order.created" and event["published"] is False
    assert event["expireAt"] - event["createdAt"] == timedelta(days=7)
    assert repo.open_orders("c-1") == 1
    with pytest.raises(Conflict, match="order o-1 exists"):
        repo.place(order("o-1"))
    assert repo.open_orders("c-1") == 1 and len(docs) == 3  # the failed transaction wrote nothing


def test_place_stamps_now_when_no_time_is_given(repo):
    before = datetime.now(timezone.utc)
    repo.place({"id": "o-2", "customerId": "c-1", "totalCents": 5, "lines": []})
    assert before <= repo.db.docs["t_orders/o-2"]["createdAt"] <= datetime.now(timezone.utc)
    assert repo_module.now().tzinfo is timezone.utc


def test_move_guards_transitions_and_closes_final_orders(repo):
    repo.place(order("o-1"))
    assert repo.move("o-1", "PAID") == "NEW"
    assert repo.db.docs["t_orders/o-1"]["history"] == {"PAID": T0}
    assert repo.open_orders("c-1") == 1  # PAID is still open
    with pytest.raises(Conflict, match="PAID -> NEW not allowed"):
        repo.move("o-1", "NEW")
    assert repo.move("o-1", "SHIPPED") == "PAID"
    assert repo.open_orders("c-1") == 0  # a final status closes the order
    with pytest.raises(Conflict, match="order o-9 not found"):
        repo.move("o-9", "PAID")
    assert repo.db.attempts[-1] == 10  # status changes retry harder than creates


def test_archive_commits_in_bounded_batches(repo, monkeypatch):
    for i in range(5):
        repo.place(order(f"o-{i}"))
    repo.db.batches.clear()
    monkeypatch.setattr(repo_module, "BATCH_LIMIT", 2)
    assert repo.archive([f"o-{i}" for i in range(5)]) == 5
    assert repo.db.batches == [2, 2, 1]
    assert all(repo.db.docs[f"t_orders/o-{i}"]["archived"] for i in range(5))
    assert repo.archive([]) == 0


def test_customer_orders_pages_newest_first(repo):
    for i in range(3):
        repo.place(order(f"o-{i}", minutes=i))
    repo.place(order("x-1", customer="c-2"))
    page, cursor = repo.customer_orders("c-1", page_size=2)
    assert [o["id"] for o in page] == ["o-2", "o-1"] and cursor is not None
    page, cursor = repo.customer_orders("c-1", page_size=2, after=cursor)
    assert [o["id"] for o in page] == ["o-0"] and cursor is None


def test_status_and_outbox_queries(repo):
    for i in range(3):
        repo.place(order(f"o-{i}", minutes=i))
    repo.move("o-1", "PAID")
    assert [o["id"] for o in repo.in_status("NEW")] == ["o-2", "o-0"]
    assert [o["id"] for o in repo.in_status("NEW", limit=1)] == ["o-2"]
    events = repo.unpublished(limit=2)
    assert [e["orderId"] for e in events] == ["o-0", "o-1"]  # oldest first, across all orders
    assert events[0]["path"] == "t_orders/o-0/t_outbox/o-0-created"
    assert repo.open_orders("nobody") == 0
