"""Unit: which tier an export is in at each age, and the bill's arithmetic.

Author: Animesh Kumar Dubey
"""

from blob_lesson import config
from blob_lesson.tiers import PRICE, monthly_bill, tier_at

BASE = config("lifecycle")["rules"][0]["definition"]["actions"]["baseBlob"]


def test_tier_by_age():
    assert [tier_at(d, BASE) for d in (0, 30, 31, 90, 91, 180, 181, 2555, 2556)] == [
        "Hot", "Hot", "Cool", "Cool", "Cold", "Cold", "Archive", "Archive", None]


def test_prices_fall_with_each_colder_tier():
    assert list(PRICE.values()) == sorted(PRICE.values(), reverse=True)


def test_without_a_policy_everything_stays_hot():
    bill = monthly_bill({}, day=365)
    assert bill["gb"] == {"Hot": 18250} and bill["transitions_usd"] == 0
