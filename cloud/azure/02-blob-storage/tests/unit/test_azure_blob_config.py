"""Unit: the account baseline, the lifecycle policy and the SAS rules.

Author: Animesh Kumar Dubey
"""

import copy
import datetime as dt

import pytest

import cloudkit
from blob_lesson import config
from blob_lesson.checks import check_account, check_lifecycle
from blob_lesson.sas import describe, read_sas, upload_sas

NOW = dt.datetime(2026, 12, 18, 9, 0, tzinfo=dt.timezone.utc)
ACC = cloudkit.AZURITE_ACCOUNT, cloudkit.AZURITE_KEY


def test_lesson_config_is_clean():
    assert check_account(config("account")) == []
    assert check_lifecycle(config("lifecycle")) == []


@pytest.mark.parametrize("path,value,fragment", [
    (("properties", "minimumTlsVersion"), "TLS1_0", "TLS1_2"),
    (("properties", "allowBlobPublicAccess"), True, "anonymous"),
    (("properties", "allowSharedKeyAccess"), True, "user delegation"),
    (("properties", "supportsHttpsTrafficOnly"), False, "HttpsTraffic"),
    (("blobServices", "isVersioningEnabled"), False, "versioning"),
    (("blobServices", "deleteRetentionPolicy"), {"enabled": False}, "deleteRetentionPolicy"),
    (("sku",), "Standard_LRS", "ZRS"),
    (("properties", "publicNetworkAccess"), None, "public network access"),  # not set means enabled
    (("networkAcls",), {"defaultAction": "Deny"}, None),  # on top of "Disabled": still fine
])
def test_account_rules(path, value, fragment):
    acc = copy.deepcopy(config("account"))
    target = acc
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert any(fragment in p for p in check_account(acc)) if fragment else check_account(acc) == []


@pytest.mark.parametrize("acls,problems", [
    ({"defaultAction": "Deny", "ipRules": [{"value": "203.0.113.0/24"}]}, 0), ({"defaultAction": "Allow"}, 1), (None, 1)])
def test_public_access_needs_network_rules_that_deny_by_default(acls, problems):
    acc = copy.deepcopy(config("account"))
    acc["properties"]["publicNetworkAccess"] = "Enabled"
    acc["networkAcls"] = acls
    assert len(check_account(acc)) == problems


def test_a_prefix_without_the_container_name_matches_nothing():
    """prefixMatch is compared with <container>/<blob>, so "exports/" means a container called exports."""
    p = copy.deepcopy(config("lifecycle"))
    p["rules"][0]["definition"]["filters"]["prefixMatch"] = ["exports/"]
    assert any("starts with the container" in x for x in check_lifecycle(p))


def base(policy):
    return policy["rules"][0]["definition"]["actions"]["baseBlob"]


def test_archive_too_soon_after_cold_costs_an_early_deletion_fee():
    p = copy.deepcopy(config("lifecycle"))
    base(p)["tierToArchive"]["daysAfterModificationGreaterThan"] = 120
    assert any("leaves Cold after 30 days (minimum 90" in x for x in check_lifecycle(p))


def test_tiers_must_get_colder_with_age_and_end_in_delete():
    p = copy.deepcopy(config("lifecycle"))
    base(p)["tierToCool"]["daysAfterModificationGreaterThan"] = 200
    del base(p)["delete"]
    problems = check_lifecycle(p)
    assert any("later and colder" in x for x in problems) and any("kept forever" in x for x in problems)


def test_a_rule_without_prefix_applies_to_everything():
    p = copy.deepcopy(config("lifecycle"))
    p["rules"][1]["definition"]["filters"].pop("prefixMatch")
    assert any("whole account" in x for x in check_lifecycle(p))


def test_read_sas_is_one_blob_read_only_https_and_short():
    q = describe(read_sas(*ACC, "orders", "exports/2026-12-17.csv", NOW))
    assert q["sp"] == "r" and q["sr"] == "b" and q["spr"] == "https"
    assert q["st"] == "2026-12-18T08:55:00Z" and q["se"] == "2026-12-18T09:15:00Z"


def test_upload_sas_creates_only_under_uploads():
    q = describe(upload_sas(*ACC, "orders", "uploads/u-1.csv", NOW))
    assert q["sp"] == "c"  # create only: with "w" the client could overwrite what it uploaded
    with pytest.raises(ValueError, match="uploads/"):
        upload_sas(*ACC, "orders", "exports/x.csv", NOW)


@pytest.mark.parametrize("minutes", [0, 61, 24 * 60])
def test_sas_lifetime_is_bounded(minutes):
    with pytest.raises(ValueError):
        read_sas(*ACC, "orders", "exports/x.csv", NOW, minutes=minutes)


def test_ip_range_is_part_of_the_signature():
    a = read_sas(*ACC, "orders", "exports/x.csv", NOW)
    b = read_sas(*ACC, "orders", "exports/x.csv", NOW, ip="203.0.113.0-203.0.113.255")
    assert describe(b)["sip"] == "203.0.113.0-203.0.113.255" and a.split("sig=")[1] != b.split("sig=")[1]
