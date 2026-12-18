"""Regression: the lifecycle bill and the shape of a signed download URL.

Author: Animesh Kumar Dubey
"""

from datetime import datetime, timezone

from cryptography.hazmat.primitives.asymmetric import rsa
from testkit import golden

from gcs_lesson import bucket_config
from gcs_lesson.costs import monthly_bill
from gcs_lesson.signed import describe, sign_v4

RULES = bucket_config()["lifecycle"]["rule"]
NEARLINE_ONLY = [{"action": {"type": "SetStorageClass", "storageClass": "NEARLINE"},
                  "condition": {"age": 30, "matchesStorageClass": ["STANDARD"]}}]


def test_monthly_bill():
    golden(__file__, "monthly-bill.json", {
        "no lifecycle, day 365": monthly_bill([], 365),
        "nearline only, day 365": monthly_bill(NEARLINE_ONLY, 365),
        "lesson lifecycle, day 365": monthly_bill(RULES, 365),
        "no lifecycle, day 730": monthly_bill([], 730),
        "lesson lifecycle, day 730": monthly_bill(RULES, 730),
    })


def test_signed_download_url_parts():
    """Everything but the signature, which depends on the key generated for the run."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    steps = sign_v4(method="GET", bucket="orders-exports", blob="exports/2026-12-17.csv",
                    signer="exports-signer@orders-prod.iam.gserviceaccount.com", private_key=key,
                    when=datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc), expires_s=900)
    golden(__file__, "signed-url.json", {"parts": describe(steps["url"]),
                                          "canonical_request": steps["canonical_request"].split("\n"),
                                          "string_to_sign": steps["string_to_sign"].split("\n")})
