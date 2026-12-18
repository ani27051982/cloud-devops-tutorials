"""A month of storage for the order exports under a lifecycle policy, tier by tier.

Author: Animesh Kumar Dubey

Prices are illustrative pay-as-you-go ZRS list prices per GB-month (USD, 2026, first 50 TB);
check the pricing page for your region before relying on the absolute numbers. The
comparison between policies is the point. Archive also charges for reads and rehydration,
which the bill below leaves out because exports older than 180 days are rarely read.
"""

from __future__ import annotations

PRICE = {"Hot": 0.0230, "Cool": 0.0125, "Cold": 0.0045, "Archive": 0.0012}
TRANSITION_PER_10K = {"Cool": 0.10, "Cold": 0.18, "Archive": 0.10}


def tier_at(age_days: int, base_actions: dict) -> str | None:
    """The tier a blob of this age is in under the policy's baseBlob actions (None: deleted)."""
    tier = "Hot"
    for action, name in (("tierToCool", "Cool"), ("tierToCold", "Cold"), ("tierToArchive", "Archive"), ("delete", None)):
        if action in base_actions and age_days > base_actions[action]["daysAfterModificationGreaterThan"]:
            tier = name
    return tier


def monthly_bill(base_actions: dict, day: int, gb_per_day: float = 50, files_per_day: int = 200) -> dict:
    """Storage after ``day`` days of daily exports, and the bill for one month at that point."""
    gb = {t: 0.0 for t in PRICE}
    for age in range(day):
        t = tier_at(age, base_actions)
        if t:
            gb[t] += gb_per_day
    storage = sum(gb[t] * PRICE[t] for t in PRICE)
    transitions = 0.0
    for action, tier in (("tierToCool", "Cool"), ("tierToCold", "Cold"), ("tierToArchive", "Archive")):
        if action in base_actions and day > base_actions[action]["daysAfterModificationGreaterThan"]:
            transitions += 30 * files_per_day / 10_000 * TRANSITION_PER_10K[tier]
    return {"gb": {t: round(v) for t, v in gb.items() if v}, "storage_usd": round(storage, 2),
            "transitions_usd": round(transitions, 2), "total_usd": round(storage + transitions, 2)}
