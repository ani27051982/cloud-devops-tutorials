"""Unit tests: the bucket's configuration passes the review rules; broken variants are caught.

Author: Animesh Kumar Dubey
"""

import copy

import boto3
import pytest

from iam_policy import Policy, Request, evaluate  # the evaluator from lesson 01
from s3_lesson import config
from s3_lesson.bucket import presign_get, presign_put, url_expiry_seconds
from s3_lesson.checks import check_bucket_policy, check_encryption, check_lifecycle
from s3_lesson.cost import monthly_bill, storage_class_at

BUCKET = "orders-exports-123456789012"
KEY_ARN = "arn:aws:kms:eu-west-1:123456789012:key/1111aaaa-2222-bbbb-3333-cccc4444dddd"


def test_lesson_configuration_is_clean():
    assert check_lifecycle(config("lifecycle")) == []
    assert check_encryption(config("encryption")) == []
    assert check_bucket_policy(config("bucket-policy", bucket=BUCKET, kms_key_arn=KEY_ARN)) == []


def test_public_access_block_has_all_four_switches_on():
    assert config("public-access-block") == dict.fromkeys(
        ["BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"], True)


@pytest.mark.parametrize("mutate,expected", [
    (lambda r: r["NoncurrentVersionExpiration"].update(NewerNoncurrentVersions=3),
     "NewerNoncurrentVersions 3 keeps the last versions of every expired object forever"),
    (lambda r: r["Transitions"].__setitem__(1, {"Days": 45, "StorageClass": "GLACIER_IR"}),
     "leaves STANDARD_IA after 15 d, billed for 30 d"),
    (lambda r: r["Transitions"].reverse(), "transitions must go down the waterfall"),
    (lambda r: r.__setitem__("Expiration", {"Days": 120}), "expires at 120 d but GLACIER_IR bills until 180 d"),
    (lambda r: r.pop("NoncurrentVersionExpiration"), "keeps every version forever"),
])
def test_broken_lifecycles_are_caught(mutate, expected):
    cfg = copy.deepcopy(config("lifecycle"))
    mutate(cfg["Rules"][0])
    assert any(expected in p for p in check_lifecycle(cfg)), check_lifecycle(cfg)


def test_an_early_move_to_standard_ia_is_accepted():
    """Since July 2026 S3 takes transitions to the IA classes from day 0; before, it refused them under 30 days."""
    cfg = copy.deepcopy(config("lifecycle"))
    cfg["Rules"][0]["Transitions"][0]["Days"] = 0
    assert check_lifecycle(cfg) == []


def test_missing_multipart_abort_is_caught():
    cfg = copy.deepcopy(config("lifecycle"))
    for r in cfg["Rules"]:
        r.pop("AbortIncompleteMultipartUpload")
    assert any("multipart" in p for p in check_lifecycle(cfg))


def test_sse_s3_and_kms_without_bucket_key_are_flagged():
    enc = copy.deepcopy(config("encryption"))
    enc["Rules"][0]["BucketKeyEnabled"] = False
    assert "without a bucket key" in check_encryption(enc)[0]
    enc["Rules"][0]["ApplyServerSideEncryptionByDefault"] = {"SSEAlgorithm": "AES256"}
    assert "SSE-KMS" in check_encryption(enc)[0]


def _bucket_decision(action, key, **context):
    pol = Policy("bucket", config("bucket-policy", bucket=BUCKET, kms_key_arn=KEY_ARN))
    who = "arn:aws:sts::123456789012:assumed-role/orders-task/1"
    allow_all = Policy("identity", {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": "s3:*", "Resource": "*"}]})
    ctx = {"aws:SecureTransport": "true", "s3:TlsVersion": "1.3", **context}
    return evaluate(Request(action, f"arn:aws:s3:::{BUCKET}/{key}", who, ctx), [allow_all], resource=[pol])


def test_bucket_policy_denies_http_old_tls_wrong_key_and_old_signatures():
    assert _bucket_decision("s3:GetObject", "exports/a.csv")
    assert not _bucket_decision("s3:GetObject", "exports/a.csv", **{"aws:SecureTransport": "false"})
    assert not _bucket_decision("s3:GetObject", "exports/a.csv", **{"s3:TlsVersion": "1.1"})
    assert not _bucket_decision("s3:GetObject", "exports/a.csv", **{"s3:signatureAge": "900000"})
    other = KEY_ARN.replace("1111", "9999")
    assert not _bucket_decision("s3:PutObject", "exports/a.csv",
                                **{"s3:x-amz-server-side-encryption-aws-kms-key-id": other})
    assert _bucket_decision("s3:PutObject", "exports/a.csv",
                            **{"s3:x-amz-server-side-encryption-aws-kms-key-id": KEY_ARN})
    # no key header at all: the bucket default (our key) applies, so the upload must not be denied
    assert _bucket_decision("s3:PutObject", "exports/a.csv")


@pytest.fixture
def offline_s3():
    return boto3.client("s3", region_name="eu-west-1", aws_access_key_id="AKIAIOSFODNN7EXAMPLE",
                        aws_secret_access_key="offline", config=boto3.session.Config(signature_version="s3v4"))


def test_presigned_urls_are_signed_offline_and_short_lived(offline_s3):
    url = presign_get(offline_s3, BUCKET, "exports/a.csv", expires=300)
    assert url_expiry_seconds(url) == 300 and "X-Amz-Signature=" in url and "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url
    with pytest.raises(ValueError):
        presign_get(offline_s3, BUCKET, "exports/a.csv", expires=7 * 24 * 3600)


def test_presigned_put_binds_key_prefix_and_content_type(offline_s3):
    url = presign_put(offline_s3, BUCKET, "uploads/receipt.png", "image/png")
    assert "content-type" in url.split("X-Amz-SignedHeaders=")[1].split("&")[0]
    with pytest.raises(ValueError):
        presign_put(offline_s3, BUCKET, "exports/overwrite.csv", "text/csv")


def test_storage_class_by_age():
    tr = config("lifecycle")["Rules"][0]["Transitions"]
    assert [storage_class_at(a, tr) for a in (0, 29, 30, 89, 90, 364)] == [
        "STANDARD", "STANDARD", "STANDARD_IA", "STANDARD_IA", "GLACIER_IR", "GLACIER_IR"]


def test_an_expired_export_is_billed_until_its_noncurrent_version_is_deleted():
    """On a versioned bucket, Expiration only adds a delete marker: the data stays as a noncurrent version."""
    rule = copy.deepcopy(config("lifecycle")["Rules"][0])
    assert monthly_bill(rule, 50, 2000, 365)["gb_by_class"]["GLACIER_IR"] == 275 * 50
    assert monthly_bill(rule, 50, 2000, 425) == monthly_bill(rule, 50, 2000, 2000)  # flat from 365 + 60 days on
    assert monthly_bill(rule, 50, 2000, 425)["gb_by_class"]["GLACIER_IR"] == (275 + 60) * 50
    rule["NoncurrentVersionExpiration"]["NewerNoncurrentVersions"] = 3  # every export has only one old version
    assert monthly_bill(rule, 50, 2000, 2000)["gb_by_class"]["GLACIER_IR"] == (2000 - 90) * 50
