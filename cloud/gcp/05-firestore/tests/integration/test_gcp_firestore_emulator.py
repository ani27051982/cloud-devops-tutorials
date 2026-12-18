"""Integration: transactions, batched writes and queries in the Firestore emulator.

Author: Animesh Kumar Dubey

Each test writes under its own collection prefix. Concurrency tests use 3 threads: the
emulator serialises transactions with locks, and more contenders only add lock waits.
"""

import os
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from firestore_lesson.repo import Conflict, OrdersRepo

PROJECT = "cdt-lessons"
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def db(firestore_emulator_host):
    old = os.environ.get("FIRESTORE_EMULATOR_HOST")
    os.environ["FIRESTORE_EMULATOR_HOST"] = firestore_emulator_host
    yield firestore.Client(project=PROJECT)
    if old is None:
        os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
    else:
        os.environ["FIRESTORE_EMULATOR_HOST"] = old


@pytest.fixture
def repo(db):
    return OrdersRepo(db, prefix=f"t{uuid.uuid4().hex[:6]}_")


def order(oid, customer="c-1", total=1000, minutes=0, **extra):
    return {"id": oid, "customerId": customer, "totalCents": total, "lines": [{"sku": "A-1", "qty": 1}],
            "createdAt": T0 + timedelta(minutes=minutes), **extra}


def race(fn, args_list):
    results, lock = [], threading.Lock()

    def run(*args):
        try:
            r = ("ok", fn(*args))
        except Conflict as e:
            r = ("conflict", str(e))
        with lock:
            results.append(r)

    threads = [threading.Thread(target=run, args=a) for a in args_list]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return results


def test_place_writes_order_outbox_and_counter_together(repo):
    repo.place(order("o-1"))
    snap = repo.orders.document("o-1").get()
    assert snap.get("status") == "NEW"
    events = list(repo.orders.document("o-1").collection(repo.outbox).stream())
    assert [e.id for e in events] == ["o-1-created"] and events[0].get("published") is False
    assert repo.open_orders("c-1") == 1
    with pytest.raises(Conflict):
        repo.place(order("o-1"))
    assert repo.open_orders("c-1") == 1  # the failed transaction wrote nothing


def test_three_racing_creates_one_wins(repo):
    results = race(repo.place, [(order("o-race"),)] * 3)
    assert sorted(r[0] for r in results) == ["conflict", "conflict", "ok"]
    assert repo.open_orders("c-1") == 1


def test_counter_increments_under_concurrency(repo):
    race(repo.place, [(order(f"o-{i}", customer="c-9"),) for i in range(3)])
    assert repo.open_orders("c-9") == 3


def test_status_transitions_are_guarded(repo):
    repo.place(order("o-2"))
    assert repo.move("o-2", "PAID") == "NEW"
    with pytest.raises(Conflict, match="PAID -> CANCELLED"):
        repo.move("o-2", "CANCELLED")
    assert repo.move("o-2", "SHIPPED") == "PAID"
    assert repo.open_orders("c-1") == 0
    snap = repo.orders.document("o-2").get()
    assert set(snap.get("history")) == {"PAID", "SHIPPED"}


def test_racing_pay_and_cancel_one_wins(repo):
    repo.place(order("o-3"))
    results = race(repo.move, [("o-3", "PAID"), ("o-3", "CANCELLED"), ("o-3", "PAID")])
    final = repo.orders.document("o-3").get().get("status")
    wins = [r for r in results if r[0] == "ok"]
    assert len(wins) == 1 and final in ("PAID", "CANCELLED")
    assert repo.open_orders("c-1") == (0 if final == "CANCELLED" else 1)


def test_archive_in_chunks(repo):
    ids = [f"o-{i:04d}" for i in range(1050)]
    for start in range(0, len(ids), 500):
        b = repo.db.batch()
        for oid in ids[start:start + 500]:
            b.set(repo.orders.document(oid), order(oid, minutes=int(oid[2:])))
        b.commit()
    assert repo.archive(ids) == 1050
    archived = repo.orders.where(filter=FieldFilter("archived", "==", True)).count().get()[0][0].value
    assert archived == 1050


def test_customer_pages_newest_first(repo):
    b = repo.db.batch()
    for i in range(25):
        b.set(repo.orders.document(f"p-{i:02d}"), order(f"p-{i:02d}", customer="c-5", minutes=i, status="NEW"))
    b.set(repo.orders.document("other"), order("other", customer="c-6", minutes=99, status="NEW"))
    b.commit()
    first, cursor = repo.customer_orders("c-5", page_size=10)
    second, cursor2 = repo.customer_orders("c-5", page_size=10, after=cursor)
    third, cursor3 = repo.customer_orders("c-5", page_size=10, after=cursor2)
    ids = [o["id"] for o in first + second + third]
    assert ids == [f"p-{i:02d}" for i in range(24, -1, -1)] and cursor3 is None


def test_status_query_and_outbox_collection_group(repo):
    for i in range(3):
        repo.place(order(f"s-{i}", minutes=i))
    repo.move("s-1", "PAID")
    assert [o["id"] for o in repo.in_status("NEW")] == ["s-2", "s-0"]
    events = repo.unpublished()
    assert [e["orderId"] for e in events] == ["s-0", "s-1", "s-2"]
