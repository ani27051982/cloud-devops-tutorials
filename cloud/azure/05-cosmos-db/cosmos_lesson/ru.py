"""A request-unit budget for the orders workload, and what it costs per month.

Author: Animesh Kumar Dubey

Request units are Cosmos DB's currency: every operation costs RUs, and a container is
provisioned in RU per second. The rules of thumb below are the documented starting points
for 1 KB items with default indexing; measure your own from the ``x-ms-request-charge``
header (the SDK returns it), because size, indexed properties and consistency change them.
The emulator reports 1 RU for everything, so the lesson's numbers come from this model.

* point read (id + partition key): 1 RU per KB;
* write: about 5 RU per KB, plus about 0.2 RU per indexed property beyond 10;
* query: a single-partition query on an index is a few RU per page; a cross-partition
  query pays a minimum per physical partition it touches.
"""

from __future__ import annotations

import math

HOURS_PER_MONTH = 730
PRICE_PER_100_RUS_HOUR = 0.008      # provisioned (manual), single region, USD
AUTOSCALE_FACTOR = 1.5              # autoscale bills the highest RU/s reached in the hour at 1.5x
SERVERLESS_PER_MILLION = 0.25       # serverless, USD per million RU


def point_read(kb: float) -> float:
    return max(1.0, math.ceil(kb))


def write(kb: float, indexed_properties: int = 10) -> float:
    return round(5 * max(1.0, kb) + 0.2 * max(0, indexed_properties - 10), 2)


def query(physical_partitions_touched: int, items_returned: int, kb: float = 1) -> float:
    return round(2.5 * physical_partitions_touched + 0.1 * items_returned * max(1.0, kb), 2)


def budget(workload: dict[str, tuple[float, float]]) -> dict:
    """workload: name -> (operations per second at peak, RU each). Returns RU/s and costs."""
    rus = {k: round(rate * each, 1) for k, (rate, each) in workload.items()}
    peak = sum(rus.values())
    provisioned = max(400, math.ceil(peak * 1.2 / 100) * 100)  # 20% headroom, 100 RU/s steps
    autoscale_max = max(1000, math.ceil(peak * 1.2 / 1000) * 1000)  # autoscale takes steps of 1,000 RU/s
    return {
        "ru_per_second_by_operation": rus,
        "peak_ru_per_second": round(peak, 1),
        "provisioned_ru_per_second": provisioned,
        "provisioned_usd_month": round(provisioned / 100 * PRICE_PER_100_RUS_HOUR * HOURS_PER_MONTH, 2),
        "autoscale_max_ru_per_second": autoscale_max,
        "autoscale_usd_month_if_peak_2h_a_day": round(
            (autoscale_max * 2 + autoscale_max / 10 * 22) / 24 / 100 * PRICE_PER_100_RUS_HOUR * AUTOSCALE_FACTOR
            * HOURS_PER_MONTH, 2),
    }


def serverless_usd_month(average_ru_per_second: float) -> float:
    return round(average_ru_per_second * 3600 * HOURS_PER_MONTH / 1e6 * SERVERLESS_PER_MILLION, 2)


# The orders workload at its everyday peak (a sale day has ten times the orders): operation -> (per second, RU each).
ORDERS_PEAK = {
    "create order (2 KB, batch with outbox)": (200, 2 * write(2)),
    "read one order": (300, point_read(2)),
    "customer's orders (1 partition, 20 items)": (200, query(1, 20, kb=2)),
    "orders in a status (fan-out, 10 partitions)": (5, query(10, 50, kb=2)),
    "status change (replace with etag)": (150, write(2)),
}
