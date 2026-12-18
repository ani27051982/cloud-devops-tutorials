"""Regression: the partition key report and the RU budget for the orders workload.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from cosmos_lesson import ru
from cosmos_lesson.partitioning import analyse, problems, workload

PEAK = ru.ORDERS_PEAK


def test_partition_key_report():
    report = analyse(workload())
    golden(__file__, "partition-keys.json", {k: v | {"problems": problems(v)} for k, v in report.items()})


def test_ru_budget():
    golden(__file__, "ru-budget.json", ru.budget(PEAK) | {"serverless_usd_month_at_this_average": ru.serverless_usd_month(
        ru.budget(PEAK)["peak_ru_per_second"] / 10)})
