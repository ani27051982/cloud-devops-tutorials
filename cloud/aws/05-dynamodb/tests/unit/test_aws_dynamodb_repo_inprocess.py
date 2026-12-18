"""Unit tests: the repository on DynamoDB in Moto in-process (no Docker); model edge cases.

Author: Animesh Kumar Dubey
"""

from decimal import Decimal

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from orders_table import model
from orders_table.repo import Conflict, IllegalTransition, OrdersRepo, table_definition

SECRET = b"unit-cursor-key"


@pytest.fixture
def repo(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": "eu-west-1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        d = table_definition("orders-unit")
        d.pop("SSESpecification")
        boto3.client("dynamodb").create_table(**d)
        r = OrdersRepo(boto3.resource("dynamodb"), "orders-unit", SECRET)
        r.create_customer("c-1", "Ada")
        yield r


def ts(i):
    return f"2026-12-18T09:00:{i:02d}.000000Z"


def place(repo, n):
    for i in range(n):
        repo.place_order(f"o-{i:02d}", "c-1", [{"item": "book", "quantity": 1, "price": 10 + i}], created_at=ts(i))


def test_table_definition_keeps_or_renames_the_table():
    assert table_definition()["TableName"] != "x"
    assert table_definition("x")["TableName"] == "x"


def test_customers_are_created_once(repo):
    with pytest.raises(ClientError) as e:
        repo.create_customer("c-1", "Ada again")
    assert e.value.response["Error"]["Code"] == "ConditionalCheckFailedException"


def test_place_and_read_an_order_with_its_lines(repo):
    header = repo.place_order("o-1", "c-1", [{"item": "book", "quantity": 2, "price": 12.5},
                                             {"item": "pen", "quantity": 3, "price": 1.2}])
    assert header["status"] == "NEW" and header["createdAt"].endswith("Z")
    order = repo.get_order("o-1")
    assert str(order["total"]) == "28.6" and [l["item"] for l in order["lines"]] == ["book", "pen"]
    assert repo.table.get_item(Key={"PK": "CUSTOMER#c-1", "SK": "#PROFILE"})["Item"]["orderCount"] == 1
    for missing in (repo.get_order, repo.get_header):
        with pytest.raises(KeyError):
            missing("o-404")
    with pytest.raises(ClientError):  # unknown customer: the whole transaction is cancelled
        repo.place_order("o-2", "c-404", [{"item": "pen", "quantity": 1, "price": 1}])


def test_pages_with_signed_cursors(repo):
    place(repo, 5)
    seen, cursor = [], None
    while True:
        page = repo.customer_orders("c-1", limit=2, cursor=cursor)
        seen += [i["orderId"] for i in page.items]
        if not (cursor := page.cursor):
            break
    assert seen == [f"o-{i:02d}" for i in range(4, -1, -1)]
    first = repo.orders_in_status("NEW", limit=2)
    assert [i["orderId"] for i in first.items] == ["o-00", "o-01"] and first.cursor
    with pytest.raises(model.BadCursor):  # a cursor is bound to its query
        repo.customer_orders("c-1", limit=2, cursor=first.cursor)
    assert [i["orderId"] for i in repo.orders_in_status("NEW", since=ts(3)).items] == ["o-03", "o-04"]


def test_status_changes_lock_optimistically(repo):
    place(repo, 1)
    paid = repo.update_status("o-00", "PAID", expected_version=1)
    assert (paid["status"], paid["version"]) == ("PAID", 2)
    with pytest.raises(Conflict):
        repo.update_status("o-00", "CANCELLED", expected_version=1)
    with pytest.raises(IllegalTransition):
        repo.update_status("o-00", "NEW", expected_version=2)
    assert repo.customer_orders("c-1").items[0]["status"] == "PAID"
    header, conflicts = repo.change_status("o-00", "SHIPPED")
    assert header["status"] == "SHIPPED" and conflicts == 0


def test_change_status_retries_then_gives_up(repo, monkeypatch):
    place(repo, 1)
    tries = []

    def always_lose(order_id, new_status, expected_version):
        tries.append(expected_version)
        raise Conflict(order_id)

    monkeypatch.setattr(repo, "update_status", always_lose)
    with pytest.raises(Conflict, match="after 3 attempts"):
        repo.change_status("o-00", "PAID", attempts=3)
    assert tries == [1, 1, 1]


def test_flagged_orders_use_the_sparse_index(repo):
    place(repo, 3)
    repo.flag("o-01", "address mismatch")
    repo.flag("o-02", "fraud score")
    assert sorted(repo.flagged()) == ["o-01", "o-02"]
    repo.unflag("o-01")
    assert repo.flagged() == ["o-02"]
    with pytest.raises(ClientError):
        repo.flag("o-404", "no such order")


def test_cursor_garbage_and_unserialisable_keys_are_refused():
    with pytest.raises(model.BadCursor, match="not a cursor"):
        model.from_cursor("a", "q", SECRET)
    with pytest.raises(TypeError):
        model.to_cursor({"k": object()}, "q", SECRET)
    assert model.from_cursor(model.to_cursor({"n": Decimal("1.5")}, "q", SECRET), "q", SECRET) == {"n": "1.5"}


def test_item_size_counts_every_kind_of_value():
    assert model.item_size({"b": True, "n": None}) == 4
    assert model.item_size({"l": [1, 2]}) == 1 + len("[1, 2]")
    assert model.item_size({"d": Decimal("-12.50")}) == 1 + 1 + 2
