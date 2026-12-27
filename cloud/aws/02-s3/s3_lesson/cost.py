"""What a lifecycle rule is worth: the monthly storage bill of a steady stream of exports.

Author: Animesh Kumar Dubey

Model: ``gb_per_day`` of new exports in ``objects_per_day`` objects, every day. After
the stream has run for ``days`` days, each day's batch is as old as it is, and the
lifecycle decides its storage class. The bucket is versioned, so ``Expiration`` only puts
a delete marker on an export: its data stays, as a noncurrent version in the class it had,
until ``NoncurrentVersionExpiration`` deletes it. The bill is storage (GB-month) plus
transition requests (per 1,000 objects moved), using the list prices below.

Prices: S3 list prices for eu-west-1 (Ireland), USD, as used in this lesson; check
https://aws.amazon.com/s3/pricing/ before you rely on them. Retrieval fees, minimum
object sizes (128 KB for IA classes) and KMS requests are left out on purpose.
"""

from __future__ import annotations

import math

PRICE_GB_MONTH = {"STANDARD": 0.023, "STANDARD_IA": 0.0125, "GLACIER_IR": 0.004, "GLACIER": 0.0036,
                  "DEEP_ARCHIVE": 0.00099}
PRICE_TRANSITION_PER_1000 = {"STANDARD_IA": 0.01, "GLACIER_IR": 0.02, "GLACIER": 0.03, "DEEP_ARCHIVE": 0.05}


def storage_class_at(age_days: int, transitions: list[dict]) -> str:
    cls = "STANDARD"
    for t in sorted(transitions, key=lambda t: t["Days"]):
        if age_days >= t["Days"]:
            cls = t["StorageClass"]
    return cls


def deleted_at(rule: dict | None) -> float:
    """The age in days at which S3 really deletes an export (written once, then expired)."""
    expire = (rule or {}).get("Expiration", {}).get("Days")
    noncurrent = (rule or {}).get("NoncurrentVersionExpiration", {})
    if expire is None or "NoncurrentDays" not in noncurrent or noncurrent.get("NewerNoncurrentVersions"):
        return math.inf  # never: it is its key's newest noncurrent version, the one S3 was told to keep
    return expire + noncurrent["NoncurrentDays"]


def monthly_bill(rule: dict | None, gb_per_day: float, objects_per_day: int, days: int) -> dict:
    """The bill for the 30 days ending on day ``days`` of the stream (USD, rounded to cents)."""
    transitions = (rule or {}).get("Transitions", [])
    expire = (rule or {}).get("Expiration", {}).get("Days", math.inf)
    gone = deleted_at(rule)
    by_class: dict[str, float] = {}
    for age in range(days):
        if age >= gone:
            continue
        cls = storage_class_at(min(age, expire), transitions)  # transitions stop at the expiration
        by_class[cls] = by_class.get(cls, 0.0) + gb_per_day
    storage = {cls: round(gb * PRICE_GB_MONTH[cls], 2) for cls, gb in sorted(by_class.items())}
    moved = sum(objects_per_day * 30 / 1000 * PRICE_TRANSITION_PER_1000[t["StorageClass"]]
                for t in transitions if t["Days"] < days)
    total = round(sum(storage.values()) + moved, 2)
    return {"gb_by_class": {k: round(v) for k, v in sorted(by_class.items())}, "storage_usd": storage,
            "transitions_usd": round(moved, 2), "total_usd": total}
