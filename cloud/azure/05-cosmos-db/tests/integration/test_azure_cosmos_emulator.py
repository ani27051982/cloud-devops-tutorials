"""Integration: the orders container in the Cosmos DB emulator (vnext, NoSQL API over http).

Author: Animesh Kumar Dubey

The emulator implements the data plane the lesson uses (items, etags, patch, batches,
queries, indexing policy, TTL settings). It reports 1 RU for every request and does not
page with max_item_count, so RU numbers and paging come from the model, not from here.
"""

import concurrent.futures as cf
import uuid

import pytest
from azure.cosmos import CosmosClient, PartitionKey, exceptions

import cloudkit
from cosmos_lesson.repo import Conflict, IllegalTransition, OrdersRepo, create_container

LINES = [{"item": "book", "quantity": 2, "price": 12.5}, {"item": "pen", "quantity": 3, "price": 1.2}]


@pytest.fixture(scope="module")
def db(cosmos_endpoint):
    client = CosmosClient(cosmos_endpoint, cloudkit.COSMOS_EMULATOR_KEY, enable_endpoint_discovery=False)
    name = f"lesson-{uuid.uuid4().hex[:6]}"
    database = client.create_database_if_not_exists(name)
    yield database
    client.delete_database(name)


@pytest.fixture(scope="module")
def repo(db):
    return OrdersRepo(create_container(db))


def oid():
    return f"o-{uuid.uuid4().hex[:10]}"


def test_indexing_policy_and_partition_key_are_applied(repo):
    props = repo.c.read()
    assert props["partitionKey"]["paths"] == ["/customerId"]
    composite = props["indexingPolicy"]["compositeIndexes"]
    assert [c["path"] for c in composite[0]] == ["/status", "/createdAt"]
    assert {"/lines/*"} <= {p["path"] for p in props["indexingPolicy"]["excludedPaths"]}


def test_place_writes_order_and_outbox_together_and_once(repo):
    o = oid()
    repo.place(o, "c-1", LINES)
    assert repo.get(o, "c-1")["total"] == 28.6
    assert [e["orderId"] for e in repo.outbox("c-1") if e["orderId"] == o] == [o]
    with pytest.raises(Conflict):
        repo.place(o, "c-1", LINES)  # same id again: the whole batch fails
    assert len([e for e in repo.outbox("c-1") if e["orderId"] == o]) == 1


def test_a_failed_batch_writes_nothing(repo):
    o = oid()
    repo.c.create_item({"id": f"evt-{o}-created", "type": "outbox", "customerId": "c-2", "orderId": "earlier"})
    with pytest.raises(Conflict):
        repo.place(o, "c-2", LINES)  # the event id collides: the order must not exist either
    with pytest.raises(exceptions.CosmosResourceNotFoundError):
        repo.get(o, "c-2")


def test_the_same_id_in_another_partition_is_another_item(repo):
    o = oid()
    repo.place(o, "c-3", LINES)
    repo.place(o, "c-4", LINES)  # uniqueness of id is per logical partition
    assert repo.get(o, "c-3")["customerId"] == "c-3" and repo.get(o, "c-4")["customerId"] == "c-4"


def test_etag_stops_the_second_writer(repo):
    o = oid()
    repo.place(o, "c-5", LINES)
    a, b = repo.get(o, "c-5"), repo.get(o, "c-5")  # two writers read the same version
    repo.move(a, "PAID")
    with pytest.raises(Conflict):
        repo.move(b, "CANCELLED")
    assert repo.get(o, "c-5")["status"] == "PAID"


def test_concurrent_writers_with_retry_make_exactly_one_transition(repo):
    o = oid()
    repo.place(o, "c-6", LINES)

    def pay(_):
        try:
            return repo.move_with_retry(o, "c-6", "PAID")
        except IllegalTransition:
            return None
    with cf.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(pay, range(4)))
    assert len([r for r in results if r]) == 1 and repo.get(o, "c-6")["status"] == "PAID"


def test_patch_increments_on_the_server_without_lost_updates(repo):
    o = oid()
    repo.place(o, "c-7", LINES)
    with cf.ThreadPoolExecutor(5) as pool:
        list(pool.map(lambda _: repo.record_payment(o, "c-7"), range(10)))
    assert repo.get(o, "c-7")["payments"] == 10


def test_single_partition_query_newest_first(repo):
    ids = [oid() for _ in range(3)]
    for i, o in enumerate(ids):
        repo.place(o, "c-8", LINES, created_at=f"2026-12-1{i}T09:00:00.000000Z")
    assert [x["id"] for x in repo.customer_orders("c-8")] == list(reversed(ids))


def test_cross_partition_query_by_status_with_the_composite_index(repo):
    a, b = oid(), oid()
    repo.place(a, "c-9", LINES, created_at="2026-12-01T09:00:00.000000Z")
    repo.place(b, "c-10", LINES, created_at="2026-12-02T09:00:00.000000Z")
    repo.move(repo.get(a, "c-9"), "CANCELLED")
    repo.move(repo.get(b, "c-10"), "CANCELLED")
    found = [x["id"] for x in repo.in_status("CANCELLED")]
    assert found.index(b) < found.index(a)


def test_items_over_2_mb_are_refused(repo):
    with pytest.raises(exceptions.CosmosHttpResponseError) as e:
        repo.c.upsert_item({"id": oid(), "customerId": "c-big", "blob": "x" * (2 * 1024 * 1024 + 1)})
    assert e.value.status_code == 413


def test_a_ttl_container_for_short_lived_records(db):
    c = db.create_container_if_not_exists("idempotency-keys", PartitionKey(path="/key"), default_ttl=86400)
    assert c.read()["defaultTtl"] == 86400
