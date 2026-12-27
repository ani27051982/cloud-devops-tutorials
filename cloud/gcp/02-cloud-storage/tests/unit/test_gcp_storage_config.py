"""Unit: the export bucket's baseline and lifecycle checks, and the lifecycle bill.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from gcs_lesson import bucket_config
from gcs_lesson.checks import check_bucket
from gcs_lesson.costs import class_at, monthly_bill

RULES = bucket_config()["lifecycle"]["rule"]


def test_lesson_bucket_is_clean():
    assert check_bucket(bucket_config()) == []


@pytest.mark.parametrize("path,value,code", [
    (("iamConfiguration", "uniformBucketLevelAccess", "enabled"), False, "GS001"),
    (("iamConfiguration", "publicAccessPrevention"), "inherited", "GS002"),
    (("versioning", "enabled"), False, "GS003"),
    (("softDeletePolicy", "retentionDurationSeconds"), "0", "GS004"),
    (("storageClass",), "NEARLINE", "GS005"),
])
def test_baseline_rules(path, value, code):
    b = bucket_config()
    node = b
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    assert [p.split()[0] for p in check_bucket(b)] == [code]


def test_transition_to_a_warmer_class():
    b = bucket_config()
    b["lifecycle"]["rule"][2]["action"]["storageClass"] = "NEARLINE"
    assert any(p.startswith("GS006") for p in check_bucket(b))


def test_transition_without_source_class():
    b = bucket_config()
    del b["lifecycle"]["rule"][0]["condition"]["matchesStorageClass"]
    assert [p.split()[0] for p in check_bucket(b)] == ["GS007"]


def test_delete_inside_archive_minimum():
    """The minimum counts from the object's creation: a lifecycle move does not start it again."""
    b = bucket_config()
    b["lifecycle"]["rule"][2]["condition"]["age"] = 200  # archived at 200 ...
    b["lifecycle"]["rule"][3]["condition"]["age"] = 300  # ... and deleted 65 days short of 365
    assert [p.split()[0] for p in check_bucket(b)] == ["GS008"]
    b = bucket_config()
    b["lifecycle"]["rule"][3]["condition"]["age"] = 400  # archived at 365: the 365 days have passed already
    assert check_bucket(b) == []
    b["lifecycle"]["rule"][3]["condition"]["age"] = 340  # deleted before it is archived: COLDLINE's 90 days count
    assert check_bucket(b) == []


def test_versioning_needs_noncurrent_cleanup_and_multipart_abort():
    b = bucket_config()
    b["lifecycle"]["rule"] = [r for r in b["lifecycle"]["rule"]
                              if r["condition"].get("isLive", True) and r["action"]["type"] != "AbortIncompleteMultipartUpload"]
    assert [p.split()[0] for p in check_bucket(b)] == ["GS009", "GS010"]


@pytest.mark.parametrize("age,cls", [(0, "STANDARD"), (29, "STANDARD"), (30, "NEARLINE"), (90, "COLDLINE"),
                                     (364, "COLDLINE"), (365, "ARCHIVE"), (2554, "ARCHIVE"), (2555, None)])
def test_class_by_age(age, cls):
    assert class_at(age, RULES) == cls


def test_noncurrent_rules_do_not_move_live_exports():
    only_noncurrent = [r for r in RULES if r["condition"].get("isLive") is False]
    assert class_at(4000, only_noncurrent) == "STANDARD"


def test_bill_falls_with_the_lifecycle():
    none = monthly_bill([], 365)
    lesson = monthly_bill(RULES, 365)
    assert none["gb"] == {"STANDARD": 18250} and none["total_usd"] == 365.0
    assert lesson["total_usd"] < none["total_usd"] / 3
    assert sum(lesson["gb"].values()) == 18250


def test_bill_does_not_mutate_rules():
    before = copy.deepcopy(RULES)
    monthly_bill(RULES, 730)
    assert RULES == before
