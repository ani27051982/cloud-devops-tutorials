"""The requests the orders task role makes (and some it must not), with the expected decision.

Author: Animesh Kumar Dubey

``table()`` evaluates every scenario against the lesson's policies (identity policy,
permissions boundary, organisation guardrails) and is stored as a golden file, so any
policy edit that changes a decision shows up in review as a one-line diff.
"""

from __future__ import annotations

from . import Request, evaluate, load

ROLE = "arn:aws:sts::123456789012:assumed-role/orders-task/7f3a"
TABLE = "arn:aws:dynamodb:eu-west-1:123456789012:table/orders"
BUCKET = "arn:aws:s3:::orders-exports-123456789012"
BASE = {"aws:SecureTransport": "true", "aws:RequestedRegion": "eu-west-1", "aws:PrincipalTag/tenant": "acme"}


def _ctx(**extra) -> dict:
    out = dict(BASE)
    for k, v in extra.items():
        out[k.replace("__", ":").replace("_SLASH_", "/")] = v
    return out


# (name, request, expected allowed)
SCENARIOS: list[tuple[str, Request, bool]] = [
    ("query own tenant", Request("dynamodb:Query", TABLE, ROLE,
                                 _ctx(**{"dynamodb:LeadingKeys": ["TENANT#acme#CUSTOMER#42"]})), True),
    ("query own tenant via GSI", Request("dynamodb:Query", TABLE + "/index/by-status", ROLE,
                                         _ctx(**{"dynamodb:LeadingKeys": ["TENANT#acme#STATUS#NEW"]})), True),
    ("query another tenant", Request("dynamodb:Query", TABLE, ROLE,
                                     _ctx(**{"dynamodb:LeadingKeys": ["TENANT#globex#CUSTOMER#7"]})), False),
    ("scan the whole table", Request("dynamodb:Scan", TABLE, ROLE, _ctx()), False),
    ("get item without a key (Null guard)", Request("dynamodb:GetItem", TABLE, ROLE, _ctx()), False),
    ("delete the table", Request("dynamodb:DeleteTable", TABLE, ROLE, _ctx()), False),
    ("upload export with KMS", Request("s3:PutObject", BUCKET + "/exports/2026-12-18.csv", ROLE,
                                       _ctx(**{"s3:x-amz-server-side-encryption": "aws:kms"})), True),
    ("upload export with SSE-S3", Request("s3:PutObject", BUCKET + "/exports/2026-12-18.csv", ROLE,
                                          _ctx(**{"s3:x-amz-server-side-encryption": "AES256"})), False),
    ("upload export unencrypted", Request("s3:PutObject", BUCKET + "/exports/2026-12-18.csv", ROLE, _ctx()), False),
    ("upload outside exports/", Request("s3:PutObject", BUCKET + "/private/keys.txt", ROLE,
                                        _ctx(**{"s3:x-amz-server-side-encryption": "aws:kms"})), False),
    ("read an export", Request("s3:GetObject", BUCKET + "/exports/2026-12-18.csv", ROLE, _ctx()), True),
    ("read an export over plain http", Request("s3:GetObject", BUCKET + "/exports/2026-12-18.csv", ROLE,
                                               _ctx(**{"aws:SecureTransport": "false"})), False),
    ("read an export from us-east-1", Request("s3:GetObject", BUCKET + "/exports/2026-12-18.csv", ROLE,
                                              _ctx(**{"aws:RequestedRegion": "us-east-1"})), False),
    ("publish an order event", Request("sns:Publish", "arn:aws:sns:eu-west-1:123456789012:orders-events",
                                       ROLE, _ctx()), True),
    ("publish to another topic", Request("sns:Publish", "arn:aws:sns:eu-west-1:123456789012:billing",
                                         ROLE, _ctx()), False),
    ("read own parameter", Request("ssm:GetParameter", "arn:aws:ssm:eu-west-1:123456789012:parameter/orders/db-url",
                                   ROLE, _ctx()), True),
    ("read another service's parameter", Request(
        "ssm:GetParameter", "arn:aws:ssm:eu-west-1:123456789012:parameter/billing/db-url", ROLE, _ctx()), False),
    ("who am I", Request("sts:GetCallerIdentity", "*", ROLE, _ctx()), True),
    ("create an IAM user", Request("iam:CreateUser", "arn:aws:iam::123456789012:user/backdoor", ROLE, _ctx()), False),
]


def decide(request: Request):
    return evaluate(request, [load("orders-service")], boundary=load("permissions-boundary"),
                    guardrails=[load("guardrails")])


def table() -> list[dict]:
    rows = []
    for name, req, _ in SCENARIOS:
        d = decide(req)
        rows.append({"scenario": name, "action": req.action, "allowed": d.allowed, "reason": d.reason,
                     "by": list(d.by)})
    return rows


if __name__ == "__main__":
    for row in table():
        print(f"{'ALLOW' if row['allowed'] else 'deny ':5}  {row['scenario']:<38} {row['reason']} {', '.join(row['by'])}")
