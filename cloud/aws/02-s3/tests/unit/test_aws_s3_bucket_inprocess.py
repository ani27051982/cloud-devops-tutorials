"""Unit tests: bucket.py against Moto in-process (no Docker), plus the review rules' edge cases.

Author: Animesh Kumar Dubey

``mock_aws`` intercepts boto3 inside the test process, so the baseline, versioning,
undelete, rollback and presigning code runs the same calls it makes against AWS.
"""

import json

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from moto import mock_aws

from s3_lesson import config
from s3_lesson.bucket import (apply_baseline, presign_get, presign_put, roll_back, undelete, upload_export,
                              url_expiry_seconds, versions)
from s3_lesson.checks import check_bucket_policy, check_encryption, check_lifecycle

REGION = "eu-west-1"


@pytest.fixture
def aws(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": REGION}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))
        key_arn = boto3.client("kms", region_name=REGION).create_key()["KeyMetadata"]["Arn"]
        yield s3, key_arn


@pytest.mark.parametrize("with_policy", [True, False])
def test_apply_baseline_sets_every_setting(aws, with_policy):
    s3, key_arn = aws
    apply_baseline(s3, "exports-a", REGION, key_arn, with_policy=with_policy)
    assert s3.get_bucket_versioning(Bucket="exports-a")["Status"] == "Enabled"
    assert s3.get_public_access_block(Bucket="exports-a")["PublicAccessBlockConfiguration"] == \
        config("public-access-block")
    rule = s3.get_bucket_encryption(Bucket="exports-a")["ServerSideEncryptionConfiguration"]["Rules"][0]
    assert rule["ApplyServerSideEncryptionByDefault"]["KMSMasterKeyID"] == key_arn
    ids = [r["ID"] for r in s3.get_bucket_lifecycle_configuration(Bucket="exports-a")["Rules"]]
    assert "exports-tiering" in ids
    if with_policy:
        sids = [s["Sid"] for s in json.loads(s3.get_bucket_policy(Bucket="exports-a")["Policy"])["Statement"]]
        assert sids[0] == "DenyPlainHttp"
    else:
        with pytest.raises(ClientError) as e:
            s3.get_bucket_policy(Bucket="exports-a")
        assert e.value.response["Error"]["Code"] == "NoSuchBucketPolicy"


def test_upload_delete_undelete_and_roll_back(aws):
    s3, key_arn = aws
    apply_baseline(s3, "exports-b", REGION, key_arn, with_policy=False)
    first = upload_export(s3, "exports-b", "exports/day.csv", b"v1", key_arn)
    assert first["ServerSideEncryption"] == "aws:kms"
    v2 = upload_export(s3, "exports-b", "exports/day.csv", b"v2", key_arn)["VersionId"]
    upload_export(s3, "exports-b", "exports/other.csv", b"x", key_arn)  # same prefix family, other key

    with pytest.raises(ValueError, match="not deleted"):
        undelete(s3, "exports-b", "exports/day.csv")

    s3.delete_object(Bucket="exports-b", Key="exports/day.csv")
    history = versions(s3, "exports-b", "exports/day.csv")
    assert [h["marker"] for h in history] == [True, False, False] and history[0]["latest"]
    assert undelete(s3, "exports-b", "exports/day.csv") == v2
    assert s3.get_object(Bucket="exports-b", Key="exports/day.csv")["Body"].read() == b"v2"

    new = roll_back(s3, "exports-b", "exports/day.csv", first["VersionId"])
    assert s3.get_object(Bucket="exports-b", Key="exports/day.csv")["Body"].read() == b"v1"
    assert versions(s3, "exports-b", "exports/day.csv")[0]["id"] == new
    assert len(versions(s3, "exports-b", "exports/day.csv")) == 3


def test_the_history_of_a_key_is_complete_beyond_one_page(aws, monkeypatch):
    s3, key_arn = aws
    apply_baseline(s3, "exports-c", REGION, key_arn, with_policy=False)
    written = [upload_export(s3, "exports-c", "exports/day.csv", b"%d" % i, key_arn)["VersionId"] for i in range(5)]
    real = s3._make_api_call  # S3 answers at most 1,000 entries a page; two make the same point

    def small_pages(operation, params):
        return real(operation, {**params, "MaxKeys": 2} if operation == "ListObjectVersions" else params)

    monkeypatch.setattr(s3, "_make_api_call", small_pages)
    assert {v["id"] for v in versions(s3, "exports-c", "exports/day.csv")} == set(written)


def test_presigned_urls_are_bounded(aws):
    s3, _ = aws
    assert url_expiry_seconds(presign_get(s3, "b", "exports/a.csv", expires=60)) == 60
    assert url_expiry_seconds(presign_put(s3, "b", "uploads/r.png", "image/png", expires=120)) == 120
    for bad in (0, 3601):
        with pytest.raises(ValueError, match="1 s to 1 h"):
            presign_get(s3, "b", "exports/a.csv", expires=bad)
    with pytest.raises(ValueError, match="uploads/"):
        presign_put(s3, "b", "exports/a.csv", "text/csv")


def test_lifecycle_rules_need_unique_ids_and_disabled_rules_are_ignored():
    cfg = {"Rules": [{"ID": "a", "Status": "Disabled", "Transitions": [{"StorageClass": "STANDARD_IA", "Days": 1}]},
                     {"ID": "a", "Status": "Enabled", "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7}}]}
    assert check_lifecycle(cfg) == ["every rule needs a unique ID"]
    assert "every rule needs a unique ID" in check_lifecycle({"Rules": [{"Status": "Disabled"}]})


def test_lifecycle_catches_a_waterfall_that_goes_back_up():
    cfg = {"Rules": [{"ID": "r", "Status": "Enabled", "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
                      "NoncurrentVersionExpiration": {"NoncurrentDays": 400},
                      "Transitions": [{"StorageClass": "GLACIER", "Days": 120},
                                      {"StorageClass": "STANDARD_IA", "Days": 100}]}]}
    assert any("down the waterfall" in p for p in check_lifecycle(cfg))


def test_encryption_without_kms_and_policies_without_sids_or_tls():
    assert check_encryption({"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}) == [
        "default encryption should be SSE-KMS (key policy and CloudTrail per decrypt)"]
    problems = check_bucket_policy({"Statement": [
        {"Effect": "Allow", "Principal": {"AWS": "*"}, "Action": "s3:GetObject", "Resource": "*"}]})
    assert problems == ["no Deny for aws:SecureTransport false: plain http is allowed",
                        "None: allows everyone", "every statement needs a Sid"]
