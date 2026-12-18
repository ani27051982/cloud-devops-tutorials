"""Unit tests: repo.py against an in-memory stand-in for a Cosmos DB container (no emulator).

Author: Animesh Kumar Dubey

The stand-in enforces what the repository relies on: ids unique per partition (409 in a
batch), an ``_etag`` that changes on every write (412 on a stale replace) and the patch
``incr`` operation. Queries are recorded and answered by partition and type, so the tests
check which query and parameters each method sends; the emulator tests run the SQL.
"""

import itertools
from types import SimpleNamespace

import pytest
from azure.core import MatchConditions
from azure.cosmos import exceptions

from cosmos_lesson import container_definition
from cosmos_lesson.repo import Conflict, IllegalTransition, OrdersRepo, create_container, now

_etags = itertools.count(1)


class FakeContainer:
    def __init__(self):
        self.items, self.queries = {}, []
        self.client_connection = SimpleNamespace(last_response_headers={"x-ms-request-charge": "6.29"})
        self.batch_status = None  # force a batch failure with this status code

    def _stamp(self, item):
        return {**item, "_etag": f'"{next(_etags)}"', "_ts": 1}

    def execute_item_batch(self, operations, partition_key):
        for i, (op, (item,)) in enumerate(operations):
            assert op == "create" and item["customerId"] == partition_key
            status = self.batch_status or (409 if (partition_key, item["id"]) in self.items else None)
            if status:
                raise exceptions.CosmosBatchOperationError(error_index=i, headers={}, status_code=status, message="batch failed",
                                                           operation_responses=[])
        for _, (item,) in operations:
            self.items[(partition_key, item["id"])] = self._stamp(item)

    def read_item(self, item, partition_key):
        return dict(self.items[(partition_key, item)])

    def replace_item(self, item, body, etag=None, match_condition=None):
        key = (body["customerId"], item)
        if match_condition == MatchConditions.IfNotModified and self.items[key]["_etag"] != etag:
            raise exceptions.CosmosAccessConditionFailedError(status_code=412, message="precondition failed")
        self.items[key] = self._stamp(body)
        return dict(self.items[key])

    def patch_item(self, item, partition_key, patch_operations):
        doc = self.items[(partition_key, item)]
        for op in patch_operations:
            assert op["op"] == "incr"
            doc[op["path"].lstrip("/")] += op["value"]
        self.items[(partition_key, item)] = self._stamp(doc)
        return dict(self.items[(partition_key, item)])

    def query_items(self, query, parameters=None, partition_key=None, enable_cross_partition_query=None):
        self.queries.append({"query": query, "parameters": parameters, "partition_key": partition_key,
                             "cross_partition": enable_cross_partition_query})
        docs = [d for (pk, _), d in self.items.items() if partition_key in (None, pk)]
        if "outbox" in query:
            return iter(d for d in docs if d["type"] == "outbox")
        return iter(sorted((d for d in docs if d["type"] == "order"), key=lambda d: d["createdAt"], reverse=True))


@pytest.fixture
def repo():
    return OrdersRepo(FakeContainer())


LINES = [{"item": "book", "quantity": 2, "price": 12.5}, {"item": "pen", "quantity": 3, "price": 1.2}]


def test_create_container_uses_the_lesson_definition():
    calls = []
    db = SimpleNamespace(create_container_if_not_exists=lambda **kw: calls.append(kw) or "proxy")
    assert create_container(db) == "proxy" and create_container(db, "orders-test") == "proxy"
    d = container_definition()
    assert calls[0]["id"] == d["id"] and calls[1]["id"] == "orders-test"
    assert calls[0]["partition_key"]["paths"] == ["/customerId"] and calls[0]["partition_key"].version == 2
    assert calls[0]["indexing_policy"] == d["indexingPolicy"] and calls[0]["default_ttl"] == d["defaultTtl"]


def test_now_is_utc_with_microseconds():
    assert now().endswith("Z") and len(now()) == len("2026-12-18T09:00:00.000000Z")


def test_place_writes_the_order_and_its_outbox_event_together(repo):
    order = repo.place("o-1", "c-1", LINES, created_at="2026-12-18T09:00:00.000000Z")
    assert order["total"] == 28.6 and order["status"] == "NEW" and order["payments"] == 0
    assert repo.get("o-1", "c-1")["lines"] == LINES
    assert [e["event"] for e in repo.outbox("c-1")] == ["order.created"]
    assert repo.charge() == 6.29
    with pytest.raises(Conflict):  # the same id again: 409 inside the batch
        repo.place("o-1", "c-1", LINES)
    assert len(repo.outbox("c-1")) == 1  # nothing of the failed batch was written


def test_other_batch_failures_are_not_conflicts(repo):
    repo.c.batch_status = 429
    with pytest.raises(exceptions.CosmosBatchOperationError):
        repo.place("o-2", "c-1", LINES)


def test_move_checks_the_transition_and_the_etag(repo):
    repo.place("o-1", "c-1", LINES)
    read = repo.get("o-1", "c-1")
    paid = repo.move(read, "PAID")
    assert paid["status"] == "PAID" and paid["_etag"] != read["_etag"]
    with pytest.raises(Conflict):  # a second writer still holding the first read
        repo.move(read, "CANCELLED")
    with pytest.raises(IllegalTransition, match="PAID -> NEW"):
        repo.move(paid, "NEW")


def test_move_with_retry_rereads_after_a_conflict(repo, monkeypatch):
    repo.place("o-1", "c-1", LINES)
    real_get, stale = repo.get, repo.get("o-1", "c-1")
    repo.move(repo.get("o-1", "c-1"), "PAID")  # someone else moves it after our first read
    reads = iter([stale])
    monkeypatch.setattr(repo, "get", lambda oid, cust: next(reads, None) or real_get(oid, cust))
    moved, conflicts = repo.move_with_retry("o-1", "c-1", "CANCELLED")
    assert moved["status"] == "CANCELLED" and conflicts == 1


def test_move_with_retry_gives_up(repo, monkeypatch):
    repo.place("o-1", "c-1", LINES)
    monkeypatch.setattr(repo, "move", lambda order, status: (_ for _ in ()).throw(Conflict(order["id"])))
    with pytest.raises(Conflict, match="after 2 attempts"):
        repo.move_with_retry("o-1", "c-1", "PAID", attempts=2)


def test_record_payment_is_a_server_side_increment(repo):
    repo.place("o-1", "c-1", LINES)
    repo.record_payment("o-1", "c-1")
    assert repo.record_payment("o-1", "c-1")["payments"] == 2


def test_queries_send_the_definition_and_its_parameters(repo):
    repo.place("o-1", "c-1", LINES, created_at="2026-12-18T09:00:00.000000Z")
    repo.place("o-2", "c-1", LINES, created_at="2026-12-18T10:00:00.000000Z")
    repo.place("o-3", "c-2", LINES)
    assert [o["id"] for o in repo.customer_orders("c-1")] == ["o-2", "o-1"]
    assert {o["id"] for o in repo.in_status("NEW")} == {"o-1", "o-2", "o-3"}
    queries = container_definition()["queries"]
    by_customer, by_status = repo.c.queries
    assert by_customer == {"query": queries["a customer's orders, newest first"], "partition_key": "c-1",
                           "parameters": [{"name": "@customer", "value": "c-1"}], "cross_partition": None}
    assert by_status == {"query": queries["orders in a status, newest first"], "partition_key": None,
                         "parameters": [{"name": "@status", "value": "NEW"}], "cross_partition": True}
