"""Unit: V4 signed URLs built step by step, compared with google-cloud-storage, and verified.

Author: Animesh Kumar Dubey

The service account key is generated for each test run; nothing secret is stored.
"""

from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.cloud.storage import _signing
from google.oauth2 import service_account

from gcs_lesson.signed import LESSON_MAX_EXPIRY, SignedUrlError, describe, sign_v4, verify_v4

WHEN = datetime(2026, 12, 18, 9, 0, 0, tzinfo=timezone.utc)
SIGNER = "exports-signer@orders-prod.iam.gserviceaccount.com"


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def creds(key):
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return service_account.Credentials.from_service_account_info(
        {"type": "service_account", "client_email": SIGNER, "private_key": pem,
         "token_uri": "https://oauth2.googleapis.com/token", "project_id": "orders-prod"})


def url(key, method="GET", blob="exports/2026-12-17 orders.csv", headers=None, expires=900):
    return sign_v4(method=method, bucket="orders-exports", blob=blob, signer=SIGNER, private_key=key,
                   when=WHEN, expires_s=expires, headers=headers)


@pytest.mark.parametrize("method,ctype", [("GET", None), ("PUT", "text/csv")])
def test_same_url_as_the_sdk(key, creds, method, ctype):
    sdk = _signing.generate_signed_url_v4(
        creds, "/orders-exports/exports/2026-12-17%20orders.csv", expiration=timedelta(seconds=900), method=method,
        content_type=ctype, _request_timestamp=WHEN.strftime("%Y%m%dT%H%M%SZ"))
    assert url(key, method, headers={"Content-Type": ctype} if ctype else None)["url"] == sdk


def test_canonical_request_shape(key):
    steps = url(key)
    lines = steps["canonical_request"].split("\n")
    assert lines[0] == "GET" and lines[1] == "/orders-exports/exports/2026-12-17%20orders.csv"
    assert lines[-1] == "UNSIGNED-PAYLOAD" and lines[-2] == "host"
    assert steps["string_to_sign"].startswith("GOOG4-RSA-SHA256\n20261218T090000Z\n20261218/auto/storage/goog4_request\n")


def test_verifies_inside_the_window(key):
    verify_v4(url(key)["url"], "GET", {}, key.public_key(), WHEN + timedelta(minutes=14))


@pytest.mark.parametrize("change,why", [
    (lambda u: u.replace("2026-12-17%20orders", "2026-12-16%20orders"), "signature"),
    (lambda u: u.replace("X-Goog-Expires=900", "X-Goog-Expires=9000"), "signature"),
    (lambda u: u.split("&X-Goog-Signature")[0], "not a V4"),
])
def test_tampering_is_detected(key, change, why):
    with pytest.raises(SignedUrlError, match=why):
        verify_v4(change(url(key)["url"]), "GET", {}, key.public_key(), WHEN + timedelta(minutes=1))


def test_expired_and_future(key):
    u = url(key)["url"]
    with pytest.raises(SignedUrlError, match="expired"):
        verify_v4(u, "GET", {}, key.public_key(), WHEN + timedelta(minutes=16))
    with pytest.raises(SignedUrlError, match="future"):
        verify_v4(u, "GET", {}, key.public_key(), WHEN - timedelta(minutes=10))


def test_method_and_signed_headers_bind(key):
    put = url(key, "PUT", headers={"Content-Type": "text/csv"})["url"]
    with pytest.raises(SignedUrlError, match="signature"):
        verify_v4(put, "GET", {"content-type": "text/csv"}, key.public_key(), WHEN)
    with pytest.raises(SignedUrlError, match="missing"):
        verify_v4(put, "PUT", {}, key.public_key(), WHEN)
    with pytest.raises(SignedUrlError, match="signature"):
        verify_v4(put, "PUT", {"content-type": "application/octet-stream"}, key.public_key(), WHEN)
    verify_v4(put, "PUT", {"Content-Type": "text/csv"}, key.public_key(), WHEN)


def test_another_key_does_not_verify(key):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(SignedUrlError, match="signature"):
        verify_v4(url(key)["url"], "GET", {}, other.public_key(), WHEN)


def test_expiry_limits(key):
    with pytest.raises(SignedUrlError):
        url(key, expires=7 * 24 * 3600 + 1)
    assert describe(url(key, expires=LESSON_MAX_EXPIRY)["url"])["expires_s"] == 900
