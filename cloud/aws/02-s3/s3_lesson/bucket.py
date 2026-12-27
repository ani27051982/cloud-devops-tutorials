"""Create the exports bucket with its baseline, and the operations the lesson demonstrates.

Author: Animesh Kumar Dubey

Every call is a plain boto3 call, so the same code runs against Moto in the tests and
against AWS with real credentials. Order matters in ``apply_baseline``: block public
access and enforce bucket-owner ownership before anything else, so there is no window
in which the bucket can be made public.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

from . import config


def apply_baseline(s3, bucket: str, region: str, kms_key_arn: str, with_policy: bool = True) -> None:
    s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": region},
                     ObjectOwnership="BucketOwnerEnforced")
    s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration=config("public-access-block"))
    s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    enc = config("encryption")
    enc["Rules"][0]["ApplyServerSideEncryptionByDefault"]["KMSMasterKeyID"] = kms_key_arn
    s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration=enc)
    s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration=config("lifecycle"))
    if with_policy:
        policy = config("bucket-policy", bucket=bucket, kms_key_arn=kms_key_arn)
        s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))


def upload_export(s3, bucket: str, key: str, body: bytes, kms_key_arn: str) -> dict:
    """Upload with explicit SSE-KMS headers (what the IAM lesson's policy demands)."""
    return s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="text/csv",
                         ServerSideEncryption="aws:kms", SSEKMSKeyId=kms_key_arn, BucketKeyEnabled=True)


def versions(s3, bucket: str, key: str) -> list[dict]:
    """Every version and delete marker of one key, newest first: ``{"id", "latest", "marker"}``."""
    out = []
    for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=key):  # 1,000 a page
        out += [{"id": v["VersionId"], "latest": v["IsLatest"], "marker": False, "when": v["LastModified"]}
                for v in page.get("Versions", []) if v["Key"] == key]
        out += [{"id": m["VersionId"], "latest": m["IsLatest"], "marker": True, "when": m["LastModified"]}
                for m in page.get("DeleteMarkers", []) if m["Key"] == key]
    out.sort(key=lambda v: (not v["latest"], -v["when"].timestamp()))
    return out


def undelete(s3, bucket: str, key: str) -> str:
    """Remove the delete marker on top, so the previous version is current again."""
    top = versions(s3, bucket, key)[0]
    if not top["marker"]:
        raise ValueError(f"{key} is not deleted")
    s3.delete_object(Bucket=bucket, Key=key, VersionId=top["id"])
    return versions(s3, bucket, key)[0]["id"]


def roll_back(s3, bucket: str, key: str, version_id: str) -> str:
    """Make an older version current by copying it on top (history is kept, nothing is deleted)."""
    resp = s3.copy_object(Bucket=bucket, Key=key, CopySource={"Bucket": bucket, "Key": key, "VersionId": version_id},
                          MetadataDirective="COPY")
    return resp["VersionId"]


def presign_get(s3, bucket: str, key: str, expires: int = 300) -> str:
    if not 1 <= expires <= 3600:
        raise ValueError("presigned GET URLs in this service live 1 s to 1 h")
    return s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=expires)


def presign_put(s3, bucket: str, key: str, content_type: str, expires: int = 300) -> str:
    """A PUT URL bound to one key and one content type: the uploader cannot pick another."""
    if not key.startswith("uploads/"):
        raise ValueError("browsers may only upload under uploads/")
    return s3.generate_presigned_url("put_object", Params={"Bucket": bucket, "Key": key, "ContentType": content_type},
                                     ExpiresIn=expires)


def url_expiry_seconds(url: str) -> int:
    return int(parse_qs(urlparse(url).query)["X-Amz-Expires"][0])
