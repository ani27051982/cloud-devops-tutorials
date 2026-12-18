"""Integration: the policies against Moto's IAM and STS, and Moto's own authorisation.

Author: Animesh Kumar Dubey

Moto validates policy documents like IAM does (MalformedPolicyDocument), issues STS
credentials, and, when started with INITIAL_NO_AUTH_ACTION_COUNT, enforces identity
policies on every later request. It does not evaluate Condition blocks, so the
differential test below only uses statements without conditions; the conditions are
covered by the evaluator's unit tests.
"""

import json

import pytest
from botocore.exceptions import ClientError

import cloudkit
from iam_policy import Policy, Request, evaluate, load

BUCKET = "orders-exports-123456789012"


def _iam(endpoint):
    return cloudkit.aws_client("iam", endpoint)


def test_every_lesson_policy_is_accepted_by_the_iam_api(moto_endpoint):
    iam = _iam(moto_endpoint)
    for name in ("orders-service", "permissions-boundary", "guardrails"):
        doc = load(name).document
        arn = iam.create_policy(PolicyName=f"it-{name}", PolicyDocument=json.dumps(doc))["Policy"]["Arn"]
        assert json.loads(json.dumps(iam.get_policy_version(PolicyArn=arn, VersionId="v1")
                                     ["PolicyVersion"]["Document"])) == doc
    for name in ("trust-ecs-tasks", "trust-github-oidc"):
        iam.create_role(RoleName=f"it-{name}", AssumeRolePolicyDocument=json.dumps(load(name).document))


def test_malformed_policy_is_rejected(moto_endpoint):
    bad = {"Version": "2012-10-17", "Statement": [{"Effect": "Permit", "Action": "s3:GetObject", "Resource": "*"}]}
    with pytest.raises(ClientError) as e:
        _iam(moto_endpoint).create_policy(PolicyName="it-bad", PolicyDocument=json.dumps(bad))
    assert e.value.response["Error"]["Code"] == "MalformedPolicyDocument"


def test_assume_role_gives_short_lived_credentials_for_the_task_role(moto_endpoint):
    iam, sts = _iam(moto_endpoint), cloudkit.aws_client("sts", moto_endpoint)
    role = iam.create_role(RoleName="orders-task", AssumeRolePolicyDocument=json.dumps(load("trust-ecs-tasks").document),
                           MaxSessionDuration=3600,
                           PermissionsBoundary=iam.create_policy(
                               PolicyName="orders-boundary",
                               PolicyDocument=json.dumps(load("permissions-boundary").document))["Policy"]["Arn"],
                           Tags=[{"Key": "tenant", "Value": "acme"}])["Role"]
    iam.put_role_policy(RoleName="orders-task", PolicyName="orders-service",
                        PolicyDocument=json.dumps(load("orders-service").document))
    assert role["PermissionsBoundary"]["PermissionsBoundaryArn"].endswith(":policy/orders-boundary")

    creds = sts.assume_role(RoleArn=role["Arn"], RoleSessionName="task-7f3a", DurationSeconds=900)["Credentials"]
    assert creds["AccessKeyId"].startswith("ASIA") and creds["SessionToken"]
    who = cloudkit.aws_client("sts", moto_endpoint, aws_access_key_id=creds["AccessKeyId"],
                              aws_secret_access_key=creds["SecretAccessKey"],
                              aws_session_token=creds["SessionToken"]).get_caller_identity()
    assert who["Arn"] == "arn:aws:sts::123456789012:assumed-role/orders-task/task-7f3a"


def _unconditional(policy: Policy) -> Policy:
    st = [s for s in policy.statements if "Condition" not in s and s["Action"] != "sts:GetCallerIdentity"]
    return Policy(policy.name + "-unconditional", {"Version": "2012-10-17", "Statement": st})


def test_moto_enforcement_agrees_with_the_evaluator():
    """A fresh Moto that authorises every request after the bootstrap calls below."""
    policy = _unconditional(load("orders-service"))
    keys = {}

    def bootstrap(iam, s3):
        yield lambda: s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "eu-west-1"})
        for key in ("exports/2026-12-18.csv", "private/keys.txt"):
            yield lambda key=key: s3.put_object(Bucket=BUCKET, Key=key, Body=b"id,item\n1,book\n")
        yield lambda: iam.create_user(UserName="orders-ci")
        yield lambda: keys.update(iam.create_access_key(UserName="orders-ci")["AccessKey"])
        yield lambda: iam.put_user_policy(UserName="orders-ci", PolicyName="orders",
                                          PolicyDocument=json.dumps(policy.document))

    steps = 6  # the number of calls yielded above: once they are spent, Moto checks every request
    with cloudkit.moto(env={"INITIAL_NO_AUTH_ACTION_COUNT": str(steps)}) as url:
        admin_iam, admin_s3 = cloudkit.aws_client("iam", url), cloudkit.aws_client("s3", url)
        calls = list(bootstrap(admin_iam, admin_s3))
        assert len(calls) == steps
        for call in calls:
            call()
        s3 = cloudkit.aws_client("s3", url, aws_access_key_id=keys["AccessKeyId"],
                                 aws_secret_access_key=keys["SecretAccessKey"])
        matrix = [
            ("s3:GetObject", "exports/2026-12-18.csv", lambda: s3.get_object(Bucket=BUCKET, Key="exports/2026-12-18.csv")),
            ("s3:GetObject", "private/keys.txt", lambda: s3.get_object(Bucket=BUCKET, Key="private/keys.txt")),
            ("s3:PutObject", "exports/new.csv", lambda: s3.put_object(Bucket=BUCKET, Key="exports/new.csv", Body=b"x")),
            ("s3:DeleteObject", "exports/2026-12-18.csv",
             lambda: s3.delete_object(Bucket=BUCKET, Key="exports/2026-12-18.csv")),
        ]
        for action, key, call in matrix:
            expected = evaluate(Request(action, f"arn:aws:s3:::{BUCKET}/{key}"), [policy]).allowed
            try:
                call()
                moto_allowed = True
            except ClientError as e:
                assert e.response["Error"]["Code"] == "AccessDenied", e
                moto_allowed = False
            assert moto_allowed is expected, f"{action} {key}: moto {moto_allowed}, evaluator {expected}"
