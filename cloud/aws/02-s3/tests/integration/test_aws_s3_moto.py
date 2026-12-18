"""Integration: the baseline applied to Moto's S3, versions, undelete, rollback, presigned URLs.

Author: Animesh Kumar Dubey
"""

import json
import uuid

import pytest
import requests
from botocore.exceptions import ClientError

import cloudkit
from s3_lesson import config
from s3_lesson.bucket import apply_baseline, presign_get, presign_put, roll_back, undelete, upload_export, versions


def _make(endpoint, with_policy):
    s3, kms = cloudkit.aws_client("s3", endpoint), cloudkit.aws_client("kms", endpoint)
    key_arn = kms.create_key(Description="orders exports")["KeyMetadata"]["Arn"]
    name = f"orders-exports-{uuid.uuid4().hex[:8]}"
    apply_baseline(s3, name, cloudkit.AWS_REGION, key_arn, with_policy=with_policy)
    return s3, name, key_arn


@pytest.fixture
def full_bucket(moto_endpoint):
    return _make(moto_endpoint, with_policy=True)


@pytest.fixture
def bucket(moto_endpoint):
    """The baseline without the bucket policy: Moto applies a policy's Deny statements but
    ignores their Condition blocks, so DenyPlainHttp would deny every request. The policy's
    conditions are tested with the lesson-01 evaluator in tests/unit."""
    return _make(moto_endpoint, with_policy=False)


def test_baseline_reads_back_exactly(full_bucket):
    s3, name, key_arn = full_bucket
    assert s3.get_bucket_versioning(Bucket=name)["Status"] == "Enabled"
    assert s3.get_public_access_block(Bucket=name)["PublicAccessBlockConfiguration"] == config("public-access-block")
    enc = s3.get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"]["Rules"][0]
    assert enc["ApplyServerSideEncryptionByDefault"] == {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": key_arn}
    assert enc["BucketKeyEnabled"] is True
    rules = {r["ID"]: r for r in s3.get_bucket_lifecycle_configuration(Bucket=name)["Rules"]}
    assert rules["exports-tiering"]["Transitions"] == config("lifecycle")["Rules"][0]["Transitions"]
    assert rules["exports-tiering"]["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 7}
    policy = json.loads(s3.get_bucket_policy(Bucket=name)["Policy"])
    assert [s["Sid"] for s in policy["Statement"]] == [
        "DenyPlainHttp", "DenyOldTls", "DenyOtherKmsKeys", "DenyPresignedUrlsOlderThan10Minutes"]
    assert s3.get_bucket_ownership_controls(Bucket=name)["OwnershipControls"]["Rules"] == [
        {"ObjectOwnership": "BucketOwnerEnforced"}]


def test_uploads_are_kms_encrypted_with_our_key(bucket):
    s3, name, key_arn = bucket
    upload_export(s3, name, "exports/a.csv", b"id\n1\n", key_arn)
    head = s3.head_object(Bucket=name, Key="exports/a.csv")
    assert head["ServerSideEncryption"] == "aws:kms" and head["SSEKMSKeyId"] == key_arn


def test_delete_is_a_marker_and_undelete_brings_the_data_back(bucket):
    s3, name, key_arn = bucket
    v1 = upload_export(s3, name, "exports/day.csv", b"v1", key_arn)["VersionId"]
    v2 = upload_export(s3, name, "exports/day.csv", b"v2", key_arn)["VersionId"]
    s3.delete_object(Bucket=name, Key="exports/day.csv")
    history = versions(s3, name, "exports/day.csv")
    assert [h["marker"] for h in history] == [True, False, False]
    assert {h["id"] for h in history if not h["marker"]} == {v1, v2}
    with pytest.raises(ClientError) as e:
        s3.get_object(Bucket=name, Key="exports/day.csv")
    assert e.value.response["Error"]["Code"] == "NoSuchKey"

    assert undelete(s3, name, "exports/day.csv") == v2
    assert s3.get_object(Bucket=name, Key="exports/day.csv")["Body"].read() == b"v2"


def test_roll_back_copies_an_old_version_on_top(bucket):
    s3, name, key_arn = bucket
    v1 = upload_export(s3, name, "exports/cfg.csv", b"good", key_arn)["VersionId"]
    upload_export(s3, name, "exports/cfg.csv", b"broken", key_arn)
    v3 = roll_back(s3, name, "exports/cfg.csv", v1)
    assert s3.get_object(Bucket=name, Key="exports/cfg.csv")["Body"].read() == b"good"
    assert [h["id"] for h in versions(s3, name, "exports/cfg.csv")][0] == v3
    assert len(versions(s3, name, "exports/cfg.csv")) == 3  # nothing was lost


def test_presigned_put_then_get_over_plain_http_clients(bucket):
    s3, name, _ = bucket
    put_url = presign_put(s3, name, "uploads/receipt.png", "image/png")
    assert requests.put(put_url, data=b"\x89PNG...", headers={"Content-Type": "image/png"}, timeout=10).status_code == 200
    got = requests.get(presign_get(s3, name, "uploads/receipt.png", expires=60), timeout=10)
    assert got.status_code == 200 and got.content == b"\x89PNG..."


def test_moto_applies_policy_denies_without_conditions(full_bucket):
    """Why the data-path tests use a bucket without the policy (see the fixture)."""
    s3, name, key_arn = full_bucket
    with pytest.raises(ClientError) as e:
        upload_export(s3, name, "exports/a.csv", b"x", key_arn)
    assert e.value.response["ResponseMetadata"]["HTTPStatusCode"] == 403


def test_presigned_url_for_a_missing_key_is_404_not_a_leak(bucket):
    s3, name, _ = bucket
    assert requests.get(presign_get(s3, name, "exports/nope.csv"), timeout=10).status_code == 404
