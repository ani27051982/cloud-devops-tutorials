"""Regression: the monthly bill of 50 GB of exports a day, with and without the lifecycle.

Author: Animesh Kumar Dubey
"""

from testkit import golden

from s3_lesson import config
from s3_lesson.cost import monthly_bill


def test_bill_after_one_year():
    rule = config("lifecycle")["Rules"][0]
    ia_only = {"Transitions": [{"Days": 30, "StorageClass": "STANDARD_IA"}]}
    out = {
        "no lifecycle, day 365": monthly_bill(None, 50, 2000, 365),
        "STANDARD_IA at 30 d, day 365": monthly_bill(ia_only, 50, 2000, 365),
        "lesson lifecycle, day 365": monthly_bill(rule, 50, 2000, 365),
        "no lifecycle, day 730": monthly_bill(None, 50, 2000, 730),
        "lesson lifecycle, day 730": monthly_bill(rule, 50, 2000, 730),
    }
    golden(__file__, "monthly-bill.json", out)


def test_rendered_bucket_policy():
    golden(__file__, "bucket-policy.json", config("bucket-policy", bucket="orders-exports-123456789012",
                                                  kms_key_arn="arn:aws:kms:eu-west-1:123456789012:key/example"))
