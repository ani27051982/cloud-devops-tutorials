"""Regression: a month's bill under three policies, and the SAS for a fixed time.

Author: Animesh Kumar Dubey

The SAS is deterministic: Azurite's public development key, a fixed clock and the
pinned SDK's service version give the same signature every run.
"""

import datetime as dt

from testkit import golden

import cloudkit
from blob_lesson import config
from blob_lesson.sas import read_sas
from blob_lesson.tiers import monthly_bill

BASE = config("lifecycle")["rules"][0]["definition"]["actions"]["baseBlob"]
COOL_ONLY = {"tierToCool": {"daysAfterModificationGreaterThan": 30}}


def test_monthly_bill():
    golden(__file__, "monthly-bill.json", {
        "no policy, day 365": monthly_bill({}, 365),
        "cool only, day 365": monthly_bill(COOL_ONLY, 365),
        "lesson policy, day 365": monthly_bill(BASE, 365),
        "no policy, day 730": monthly_bill({}, 730),
        "lesson policy, day 730": monthly_bill(BASE, 730),
    })


def test_read_sas_for_a_fixed_time():
    now = dt.datetime(2026, 12, 18, 9, 0, tzinfo=dt.timezone.utc)
    golden(__file__, "read-sas.txt",
           read_sas(cloudkit.AZURITE_ACCOUNT, cloudkit.AZURITE_KEY, "orders", "exports/2026-12-17.csv", now) + "\n")
