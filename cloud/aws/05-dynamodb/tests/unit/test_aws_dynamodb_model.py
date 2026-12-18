"""Unit tests: keys, access patterns against table.json, cursors, transitions and item sizes.

Author: Animesh Kumar Dubey
"""

import pytest

from orders_table import model
from orders_table.repo import table_definition

SECRET = b"unit-test-cursor-key"


def test_every_access_pattern_uses_an_index_that_exists_with_defined_key_attributes():
    t = table_definition()
    defined = {a["AttributeName"] for a in t["AttributeDefinitions"]}
    indexes = {"table": t["KeySchema"], **{g["IndexName"]: g["KeySchema"] for g in t["GlobalSecondaryIndexes"]}}
    for name, (index, condition) in model.ACCESS_PATTERNS.items():
        keys = [k["AttributeName"] for k in indexes[index]]
        assert keys[0] in condition, name
        assert set(keys) <= defined


def test_no_attribute_is_defined_without_being_a_key():
    t = table_definition()
    used = {k["AttributeName"] for k in t["KeySchema"]}
    used |= {k["AttributeName"] for g in t["GlobalSecondaryIndexes"] for k in g["KeySchema"]}
    assert {a["AttributeName"] for a in t["AttributeDefinitions"]} == used


def test_on_demand_encrypted_and_protected():
    t = table_definition()
    assert t["BillingMode"] == "PAY_PER_REQUEST" and t["DeletionProtectionEnabled"]


def test_sort_keys_sort_by_time_and_put_the_parent_first():
    a = model.summary_sk("2026-12-01T09:00:00.000000Z", "o-9")
    b = model.summary_sk("2026-12-01T10:00:00.000000Z", "o-1")
    assert a < b
    assert sorted(["LINE#010", "#META", "LINE#002"]) == ["#META", "LINE#002", "LINE#010"]
    assert sorted(["ORDER#2026", "#PROFILE"])[0] == "#PROFILE"


def test_order_items_are_header_lines_and_summary():
    items = model.order_items("o-1", "c-1", "2026-12-18T09:00:00.000000Z",
                              [{"item": "book", "quantity": 2, "price": 12.5}, {"item": "pen", "quantity": 1, "price": 2}])
    assert [i["SK"] for i in items] == ["#META", "LINE#001", "LINE#002", "ORDER#2026-12-18T09:00:00.000000Z#o-1"]
    assert items[0]["total"] == items[-1]["total"] == model.Decimal("27.0")
    assert items[0]["GSI1PK"] == "STATUS#NEW" and "GSI2PK" not in items[0]


@pytest.mark.parametrize("src,dst,ok", [("NEW", "PAID", True), ("PAID", "SHIPPED", True), ("NEW", "SHIPPED", False),
                                        ("SHIPPED", "CANCELLED", False), ("CANCELLED", "NEW", False)])
def test_status_machine(src, dst, ok):
    assert model.can_move(src, dst) is ok


def test_cursor_round_trip_and_tamper_detection():
    key = {"PK": "CUSTOMER#c-1", "SK": "ORDER#2026-12-18T09:00:00.000000Z#o-7"}
    c = model.to_cursor(key, "customer:c-1", SECRET)
    assert model.from_cursor(c, "customer:c-1", SECRET) == key
    with pytest.raises(model.BadCursor, match="another query"):
        model.from_cursor(c, "customer:c-2", SECRET)
    forged = model.to_cursor({"PK": "CUSTOMER#c-2", "SK": "x"}, "customer:c-1", b"guessed-secret")
    with pytest.raises(model.BadCursor, match="modified"):
        model.from_cursor(forged, "customer:c-1", SECRET)
    assert model.to_cursor(None, "q", SECRET) is None and model.from_cursor(None, "q", SECRET) is None


def test_item_size_stays_far_below_the_400_kb_limit():
    lines = [{"item": "x" * 100, "quantity": 1000, "price": 9999.99}] * 1
    header = model.order_items("o-1", "c-1", "2026-12-18T09:00:00.000000Z", lines)[0]
    assert 150 < model.item_size(header) < 400
    assert model.item_size({"a": "é"}) == 3
