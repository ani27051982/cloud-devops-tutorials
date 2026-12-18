"""A month of storage for the order exports under a lifecycle configuration, class by class.

Author: Animesh Kumar Dubey

Prices are illustrative regional list prices per GB-month in USD (2026); check the
pricing page for your region before relying on the absolute numbers. The comparison
between configurations is the point. Retrieval fees for colder classes are left out
because exports older than a month are rarely read.
"""

from __future__ import annotations

PRICE = {"STANDARD": 0.020, "NEARLINE": 0.010, "COLDLINE": 0.004, "ARCHIVE": 0.0012}
CLASS_A_PER_10K = {"NEARLINE": 0.10, "COLDLINE": 0.20, "ARCHIVE": 0.50}  # a SetStorageClass is a Class A op


def class_at(age_days: int, rules: list[dict]) -> str | None:
    """The class an export of this age is in (None: deleted)."""
    cls = "STANDARD"
    for r in sorted((r for r in rules if r["condition"].get("isLive", True) is not False and "age" in r["condition"]),
                    key=lambda r: r["condition"]["age"]):
        if age_days >= r["condition"]["age"]:
            if r["action"]["type"] == "SetStorageClass":
                cls = r["action"]["storageClass"]
            elif r["action"]["type"] == "Delete":
                return None
    return cls


def monthly_bill(rules: list[dict], day: int, gb_per_day: float = 50, files_per_day: int = 200) -> dict:
    gb = {c: 0.0 for c in PRICE}
    for age in range(day):
        c = class_at(age, rules)
        if c:
            gb[c] += gb_per_day
    storage = sum(gb[c] * PRICE[c] for c in PRICE)
    ops = sum(30 * files_per_day / 10_000 * CLASS_A_PER_10K[r["action"]["storageClass"]]
              for r in rules if r["action"]["type"] == "SetStorageClass" and day > r["condition"]["age"])
    return {"gb": {c: round(v) for c, v in gb.items() if v}, "storage_usd": round(storage, 2),
            "transitions_usd": round(ops, 2), "total_usd": round(storage + ops, 2)}
