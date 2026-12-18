"""Integration: the single table in Moto: transactions, pagination, GSIs, optimistic locking.

Author: Animesh Kumar Dubey
"""

import concurrent.futures as cf
import uuid

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError

import cloudkit
from orders_table.repo import Conflict, IllegalTransition, OrdersRepo, table_definition

SECRET = b"integration-cursor-key"


@pytest.fixture
def repo(moto_endpoint):
    name = f"orders-{uuid.uuid4().hex[:6]}"
    d = table_definition(name)
    d.pop("SSESpecification")  # Moto takes it, but table creation is all the test needs
    cloudkit.aws_client("dynamodb", moto_endpoint).create_table(**d)
    res = boto3.resource("dynamodb", endpoint_url=moto_endpoint, region_name=cloudkit.AWS_REGION,
                         config=Config(max_pool_connections=20), **cloudkit.AWS_TEST_KEYS)
    r = OrdersRepo(res, name, SECRET)
    r.create_customer("c-1", "Ada")
    r.create_customer("c-2", "Grace")
    return r


def ts(i):
    return f"2026-12-18T09:{i // 60:02d}:{i % 60:02d}.000000Z"


def place(repo, n, customer="c-1", start=0):
    for i in range(start, start + n):
        repo.place_order(f"o-{i:03d}", customer, [{"item": "book", "quantity": 1, "price": 10 + i}], created_at=ts(i))


def test_one_order_is_one_query_header_first(repo):
    repo.place_order("o-1", "c-1", [{"item": "book", "quantity": 2, "price": 12.5},
                                     {"item": "pen", "quantity": 3, "price": 1.2}])
    order = repo.get_order("o-1")
    assert order["SK"] == "#META" and str(order["total"]) == "28.6"
    assert [l["item"] for l in order["lines"]] == ["book", "pen"]
    profile = repo.table.get_item(Key={"PK": "CUSTOMER#c-1", "SK": "#PROFILE"})["Item"]
    assert profile["orderCount"] == 1


def test_transaction_is_all_or_nothing(repo):
    place(repo, 1)
    with pytest.raises(ClientError) as e:  # same order id again: the header's condition fails
        repo.place_order("o-000", "c-1", [{"item": "pen", "quantity": 1, "price": 1}], created_at=ts(500))
    assert e.value.response["Error"]["Code"] == "TransactionCanceledException"
    assert len(repo.customer_orders("c-1", limit=50).items) == 1  # no second summary item
    assert repo.table.get_item(Key={"PK": "CUSTOMER#c-1", "SK": "#PROFILE"})["Item"]["orderCount"] == 1
    with pytest.raises(ClientError):  # unknown customer: the profile update's condition fails
        repo.place_order("o-x", "c-404", [{"item": "pen", "quantity": 1, "price": 1}])
    with pytest.raises(KeyError):
        repo.get_order("o-x")


def test_pagination_newest_first_with_opaque_cursors(repo):
    place(repo, 25)
    place(repo, 3, customer="c-2", start=100)
    pages, cursor = [], None
    while True:
        page = repo.customer_orders("c-1", limit=10, cursor=cursor)
        pages.append([i["orderId"] for i in page.items])
        cursor = page.cursor
        if not cursor:
            break
    assert [len(p) for p in pages[:3]] == [10, 10, 5]
    flat = [o for p in pages for o in p]
    assert flat == [f"o-{i:03d}" for i in range(24, -1, -1)]


def test_status_index_and_time_range(repo):
    place(repo, 6)
    for oid in ("o-001", "o-003"):
        repo.change_status(oid, "PAID")
    new = repo.orders_in_status("NEW", limit=10).items
    assert [i["orderId"] for i in new] == ["o-000", "o-002", "o-004", "o-005"]  # oldest first
    assert set(new[0]) >= {"orderId", "customerId", "total", "status", "version"}  # INCLUDE projection
    since = repo.orders_in_status("NEW", since=ts(4)).items
    assert [i["orderId"] for i in since] == ["o-004", "o-005"]
    assert [i["orderId"] for i in repo.orders_in_status("PAID").items] == ["o-001", "o-003"]


def test_optimistic_lock_one_writer_wins(repo):
    place(repo, 1)
    v = int(repo.get_header("o-000")["version"])
    repo.update_status("o-000", "PAID", expected_version=v)
    with pytest.raises(Conflict):  # a second writer that read the same version
        repo.update_status("o-000", "CANCELLED", expected_version=v)
    h = repo.get_header("o-000")
    assert (h["status"], h["version"]) == ("PAID", v + 1)
    summary = repo.customer_orders("c-1").items[0]
    assert summary["status"] == "PAID"  # the summary copy moved in the same transaction


def test_concurrent_writers_with_retries_never_lose_an_update(repo):
    """Ten threads race to move o-000 NEW -> PAID; exactly one transition happens."""
    place(repo, 1)

    def try_pay(_):
        try:
            return repo.change_status("o-000", "PAID")
        except IllegalTransition:
            return None  # someone else already paid it: re-reading showed the new state

    with cf.ThreadPoolExecutor(10) as pool:
        results = list(pool.map(try_pay, range(10)))
    winners = [r for r in results if r]
    assert len(winners) == 1 and repo.get_header("o-000")["version"] == 2


def test_illegal_transition_is_refused_before_writing(repo):
    place(repo, 1)
    with pytest.raises(IllegalTransition):
        repo.change_status("o-000", "SHIPPED")


def test_sparse_index_holds_only_flagged_orders(repo):
    place(repo, 5)
    repo.flag("o-002", "address mismatch")
    repo.flag("o-004", "fraud score 0.93")
    assert sorted(repo.flagged()) == ["o-002", "o-004"]
    repo.unflag("o-002")
    assert repo.flagged() == ["o-004"]
