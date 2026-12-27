"""Compare partition key candidates on a synthetic orders workload.

Author: Animesh Kumar Dubey

A good partition key spreads storage and writes evenly and lets the frequent reads name
one partition. For each candidate the report gives:

* ``distinct``: number of logical partitions in the sample;
* ``largest_logical_gb``: the biggest one after ``scale_to_orders`` orders (each logical
  partition is capped at 20 GB);
* ``hot_partition_ru_s``: RU/s the busiest value takes at the peak write rate (a physical
  partition serves at most 10,000 RU/s, whatever the container has). A key that has the
  same value in every new order takes *all* of them: today's day, or the status NEW;
* ``single_partition_reads``: the share of reads that can name one partition.
"""

from __future__ import annotations

import random
from collections import Counter

LOGICAL_PARTITION_LIMIT_GB = 20
PHYSICAL_PARTITION_RU_S = 10_000
CANDIDATES = ("customerId", "status", "createdDay", "id")
SAME_IN_EVERY_NEW_ORDER = {"createdDay", "status"}

# reads per second at peak by query, and the field each query filters on
READS = {"one order (point read)": (300, "id+pk"), "customer's orders": (200, "customerId"),
         "orders in a status (ops dashboard)": (5, "status")}
PEAK_WRITES_PER_S = 2_000   # a sale day
WRITE_RU = 10               # a 2 KB order with default indexing (ru.write(2))


def workload(customers: int = 50_000, orders: int = 400_000, seed: int = 7) -> list[dict]:
    """Orders with a skewed customer distribution: a few business buyers order a lot."""
    rnd = random.Random(seed)
    weights = [1 / (i + 1) ** 0.8 for i in range(customers)]
    picks = rnd.choices(range(customers), weights=weights, k=orders)
    statuses = rnd.choices(["NEW", "PAID", "SHIPPED", "CANCELLED"], weights=[5, 10, 80, 5], k=orders)
    days = [rnd.randrange(365) for _ in range(orders)]
    return [{"id": f"o-{i}", "customerId": f"c-{c}", "status": s, "createdDay": d}
            for i, (c, s, d) in enumerate(zip(picks, statuses, days))]


def analyse(orders: list[dict], kb_per_order: float = 2.0, scale_to_orders: int = 200_000_000) -> dict:
    factor = scale_to_orders / len(orders)
    total_reads = sum(r for r, _ in READS.values())
    report = {}
    for key in CANDIDATES:
        counts = Counter(o[key] for o in orders)
        top = counts.most_common(1)[0][1]
        largest_gb = top * factor * kb_per_order / 1024 / 1024
        write_share = 1.0 if key in SAME_IN_EVERY_NEW_ORDER else top / len(orders)
        single = sum(r for r, f in READS.values() if f in (key, "id+pk"))
        report[key] = {
            "distinct": len(counts),
            "largest_logical_gb": round(largest_gb, 1),
            "hot_partition_ru_s": round(write_share * PEAK_WRITES_PER_S * WRITE_RU),
            "single_partition_reads": round(single / total_reads, 3),
        }
    return report


def problems(entry: dict) -> list[str]:
    out = []
    if entry["largest_logical_gb"] > LOGICAL_PARTITION_LIMIT_GB:
        out.append(f"largest logical partition {entry['largest_logical_gb']} GB > 20 GB")
    if entry["hot_partition_ru_s"] > PHYSICAL_PARTITION_RU_S:
        out.append(f"hot partition needs {entry['hot_partition_ru_s']} RU/s > 10,000")
    if entry["single_partition_reads"] < 0.9:
        out.append(f"only {entry['single_partition_reads']:.0%} of reads name one partition")
    return out


def verdict(report: dict) -> str:
    ok = [k for k, r in report.items() if not problems(r)]
    return ok[0] if ok else "none: use a hierarchical key"
