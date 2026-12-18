"""Regression: the items one order writes, i.e. the entity chart, as stored JSON.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from orders_table import model


def test_items_for_one_order():
    items = model.order_items("o-1001", "c-42", "2026-12-18T09:00:00.000000Z",
                              [{"item": "book", "quantity": 2, "price": 12.5}, {"item": "pen", "quantity": 3, "price": 1.2}])
    golden(__file__, "order-items.json",
           [{k: str(v) if isinstance(v, model.Decimal) else v for k, v in i.items()} for i in items])


def test_access_patterns():
    golden(__file__, "access-patterns.json", model.ACCESS_PATTERNS)
