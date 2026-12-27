"""Unit: the container definition, the partition key comparison and the RU model.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from cosmos_lesson import container_definition
from cosmos_lesson.checks import check_container, composite_covers, order_by
from cosmos_lesson.partitioning import analyse, problems, verdict, workload
from cosmos_lesson import ru

C = container_definition()


def test_the_container_is_clean():
    assert check_container(C) == []


def test_order_by_parsing_and_composite_direction_rules():
    assert order_by("SELECT * FROM c ORDER BY c.status ASC, c.createdAt DESC") == [
        ("/status", "ascending"), ("/createdAt", "descending")]
    ci = [{"path": "/status", "order": "ascending"}, {"path": "/createdAt", "order": "descending"}]
    assert composite_covers(ci, [("/status", "ascending"), ("/createdAt", "descending")])
    assert composite_covers(ci, [("/status", "descending"), ("/createdAt", "ascending")])  # all reversed
    assert not composite_covers(ci, [("/status", "ascending"), ("/createdAt", "ascending")])


@pytest.mark.parametrize("change,fragment", [
    (lambda c: c["partitionKey"].update(paths=["/status"]), "few values"),
    (lambda c: c["indexingPolicy"].update(indexingMode="lazy"), "consistent"),
    (lambda c: c["indexingPolicy"].update(compositeIndexes=[]), "composite index"),
    (lambda c: c["indexingPolicy"].update(excludedPaths=[]), "/lines/*"),
    (lambda c: c["partitionKey"].update(version=1), "version 2"),
])
def test_container_rules(change, fragment):
    c = copy.deepcopy(C)
    change(c)
    assert any(fragment in p for p in check_container(c))


def test_customer_id_is_the_only_candidate_without_problems():
    report = analyse(workload(orders=60_000))
    assert verdict(report) == "customerId"
    assert any("20 GB" in p for p in problems(report["status"]))
    assert any("RU/s" in p for p in problems(report["createdDay"]))  # every new order lands on today
    assert any("reads" in p for p in problems(report["id"]))        # a customer's list fans out


def test_status_sends_every_new_order_to_one_value_whatever_the_status_mix_is():
    """80% of the stored orders are SHIPPED, but no order is written as SHIPPED: they all start as NEW."""
    report = analyse(workload(orders=60_000))
    assert report["status"]["hot_partition_ru_s"] == report["createdDay"]["hot_partition_ru_s"] == 20_000


def test_ru_rules_of_thumb():
    assert ru.point_read(1) == 1 and ru.point_read(4.2) == 5
    assert ru.write(1) == 5 and ru.write(2, indexed_properties=20) == 12
    assert ru.query(1, 10) < ru.query(10, 10)


def test_budget_rounds_up_with_headroom_and_a_400_floor():
    assert ru.budget({"reads": (10, 1)})["provisioned_ru_per_second"] == 400
    b = ru.budget({"writes": (100, 10)})
    assert b["peak_ru_per_second"] == 1000 and b["provisioned_ru_per_second"] == 1200
    assert b["autoscale_max_ru_per_second"] == 2000  # autoscale takes steps of 1,000 RU/s
    # 2 h at 2,000 and 22 h at the 10% floor of 200, at 1.5 x the manual price
    assert b["autoscale_usd_month_if_peak_2h_a_day"] == round((2 * 20 + 22 * 2) / 24 * 0.008 * 1.5 * 730, 2)
