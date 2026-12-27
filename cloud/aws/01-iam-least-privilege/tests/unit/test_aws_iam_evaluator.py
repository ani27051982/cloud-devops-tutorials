"""Unit tests: the evaluator's rules, one AWS behaviour per test, and the lesson's scenarios.

Author: Animesh Kumar Dubey
"""

import copy

import pytest

from iam_policy import Policy, Request, evaluate, load
from iam_policy.evaluator import conditions_hold, wildcard_match
from iam_policy.scenarios import BASE, ROLE, SCENARIOS, decide

ALICE = "arn:aws:iam::123456789012:user/alice"


def pol(*statements, name="p"):
    return Policy(name, {"Version": "2012-10-17", "Statement": list(statements)})


def allow(action, resource="*", **extra):
    return {"Effect": "Allow", "Action": action, "Resource": resource, **extra}


def deny(action, resource="*", **extra):
    return {"Effect": "Deny", "Action": action, "Resource": resource, **extra}


@pytest.mark.parametrize("name,request_,expected", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_every_scenario_gets_the_expected_decision(name, request_, expected):
    assert decide(request_).allowed is expected, decide(request_)


def test_default_is_implicit_deny():
    d = evaluate(Request("s3:GetObject", "arn:aws:s3:::b/k"), [])
    assert not d and d.reason.startswith("implicit deny")


def test_explicit_deny_beats_any_allow():
    d = evaluate(Request("s3:GetObject", "arn:aws:s3:::b/k"),
                 [pol(allow("s3:*")), pol(deny("s3:GetObject", "arn:aws:s3:::b/*", Sid="NoB"), name="d")])
    assert not d and d.reason == "explicit deny" and d.by == ("d/NoB",)


def test_actions_are_case_insensitive_resources_are_not():
    p = [pol(allow("S3:getobject", "arn:aws:s3:::Bucket/*"))]
    assert evaluate(Request("s3:GetObject", "arn:aws:s3:::Bucket/a"), p)
    assert not evaluate(Request("s3:GetObject", "arn:aws:s3:::bucket/a"), p)


def test_wildcards_question_mark_and_star():
    assert wildcard_match("s3:Get*", "s3:GetObjectAcl", ignore_case=True)
    assert wildcard_match("arn:aws:s3:::logs-202?/*", "arn:aws:s3:::logs-2026/x/y")
    assert not wildcard_match("arn:aws:s3:::logs-202?/*", "arn:aws:s3:::logs-20261/x")


def test_not_action_allows_everything_else_including_future_actions():
    p = [pol({"Effect": "Allow", "NotAction": "iam:*", "Resource": "*"})]
    assert evaluate(Request("bedrock:InvokeModel", "*"), p)  # a service that did not exist when written
    assert not evaluate(Request("iam:CreateUser", "*"), p)


def test_policy_variable_scopes_a_user_to_a_home_prefix():
    p = [pol(allow("s3:*", "arn:aws:s3:::home/${aws:username}/*"))]
    me = {"aws:username": "alice"}
    assert evaluate(Request("s3:PutObject", "arn:aws:s3:::home/alice/cv.pdf", ALICE, me), p)
    assert not evaluate(Request("s3:PutObject", "arn:aws:s3:::home/bob/cv.pdf", ALICE, me), p)


def test_policy_variable_value_cannot_inject_a_wildcard():
    p = [pol(allow("s3:GetObject", "arn:aws:s3:::home/${aws:username}/*"))]
    sneaky = {"aws:username": "*"}
    assert not evaluate(Request("s3:GetObject", "arn:aws:s3:::home/bob/cv.pdf", ALICE, sneaky), p)


def test_missing_policy_variable_means_no_match():
    p = [pol(allow("s3:GetObject", "arn:aws:s3:::home/${aws:PrincipalTag/team}/*"))]
    assert not evaluate(Request("s3:GetObject", "arn:aws:s3:::home/x/y"), p)


@pytest.mark.parametrize("block,ctx,expected", [
    ({"StringEquals": {"aws:RequestedRegion": ["eu-west-1", "eu-central-1"]}}, {"aws:RequestedRegion": "eu-central-1"}, True),
    ({"StringEquals": {"aws:RequestedRegion": "eu-west-1"}}, {}, False),
    ({"StringEqualsIfExists": {"aws:RequestedRegion": "eu-west-1"}}, {}, True),
    ({"StringNotEquals": {"aws:RequestedRegion": ["eu-west-1"]}}, {}, True),
    ({"StringNotEquals": {"aws:RequestedRegion": ["eu-west-1", "eu-central-1"]}}, {"aws:RequestedRegion": "eu-west-1"}, False),
    ({"Bool": {"aws:SecureTransport": "false"}}, {"aws:SecureTransport": "false"}, True),
    ({"Bool": {"aws:MultiFactorAuthPresent": "true"}}, {}, False),
    ({"NumericLessThan": {"aws:MultiFactorAuthAge": "3600"}}, {"aws:MultiFactorAuthAge": "1200"}, True),
    ({"DateLessThan": {"aws:CurrentTime": "2027-01-01T00:00:00Z"}}, {"aws:CurrentTime": "2026-12-18T09:00:00Z"}, True),
    ({"IpAddress": {"aws:SourceIp": "10.0.0.0/8"}}, {"aws:SourceIp": "10.20.30.40"}, True),
    ({"NotIpAddress": {"aws:SourceIp": ["10.0.0.0/8"]}}, {"aws:SourceIp": "192.0.2.1"}, True),
    ({"ArnLike": {"aws:SourceArn": "arn:aws:ecs:eu-west-1:123456789012:*"}},
     {"aws:SourceArn": "arn:aws:ecs:eu-west-1:123456789012:task/c/abc"}, True),
    ({"ArnLike": {"aws:SourceArn": "arn:aws:ecs:eu-west-1:123456789012:*"}},
     {"aws:SourceArn": "arn:aws:ecs:eu-west-1:999999999999:task/c/abc"}, False),
    ({"Null": {"aws:TokenIssueTime": "true"}}, {}, True),
    ({"Null": {"aws:TokenIssueTime": "false"}}, {}, False),
    ({"StringLike": {"s3:prefix": "home/${aws:username}/*"}},
     {"s3:prefix": "home/alice/docs", "aws:username": "alice"}, True),
])
def test_condition_operators(block, ctx, expected):
    assert conditions_hold(block, Request("x:Y", "*", ALICE, ctx)) is expected


def test_condition_keys_are_case_insensitive():
    assert conditions_hold({"Bool": {"AWS:SecureTransport": "true"}}, Request("x:Y", "*", ALICE, {"aws:securetransport": "true"}))


def test_for_all_values_is_true_when_the_key_is_missing():
    """The pitfall the orders policy guards against with a Null condition."""
    block = {"ForAllValues:StringLike": {"dynamodb:LeadingKeys": ["TENANT#acme#*"]}}
    assert conditions_hold(block, Request("dynamodb:Scan", "*", ALICE, {}))
    guarded = {**block, "Null": {"dynamodb:LeadingKeys": "false"}}
    assert not conditions_hold(guarded, Request("dynamodb:Scan", "*", ALICE, {}))


def test_for_any_value_versus_for_all_values():
    tags = {"aws:TagKeys": ["team", "cost-centre"]}
    any_ = {"ForAnyValue:StringEquals": {"aws:TagKeys": ["team"]}}
    all_ = {"ForAllValues:StringEquals": {"aws:TagKeys": ["team"]}}
    assert conditions_hold(any_, Request("x:Y", "*", ALICE, tags))
    assert not conditions_hold(all_, Request("x:Y", "*", ALICE, tags))


def test_for_any_value_is_false_when_the_key_is_missing_also_when_negated():
    """No values means no value can satisfy it; only the unprefixed negated operators are true on a missing key."""
    for op in ("StringEquals", "StringNotEquals", "StringNotLike"):
        assert not conditions_hold({f"ForAnyValue:{op}": {"aws:TagKeys": ["team"]}}, Request("x:Y", "*", ALICE, {}))
    assert conditions_hold({"StringNotEquals": {"aws:TagKeys": ["team"]}}, Request("x:Y", "*", ALICE, {}))


def test_a_variable_in_an_arn_condition_cannot_inject_a_wildcard():
    """ArnEquals matches wildcards like ArnLike, so a substituted ``*`` must stay a literal there too."""
    for op in ("ArnEquals", "ArnLike"):
        block = {op: {"aws:SourceArn": "arn:aws:sns:eu-west-1:123456789012:${aws:username}"}}
        ctx = {"aws:SourceArn": "arn:aws:sns:eu-west-1:123456789012:billing"}
        assert not conditions_hold(block, Request("x:Y", "*", ALICE, {**ctx, "aws:username": "*"})), op
        assert conditions_hold(block, Request("x:Y", "*", ALICE, {**ctx, "aws:username": "billing"})), op


def test_the_region_guardrail_leaves_global_services_alone():
    """IAM lives in us-east-1: without ``iam:*`` in NotAction the guardrail would deny every IAM call."""
    guardrails = load("guardrails")
    list_roles = Request("iam:ListRoles", "*", ALICE, {"aws:SecureTransport": "true", "aws:RequestedRegion": "us-east-1"})
    reader = [pol(allow("iam:ListRoles"))]
    assert evaluate(list_roles, reader, guardrails=[guardrails])
    broken = copy.deepcopy(guardrails.document)
    region = next(s for s in broken["Statement"] if s["Sid"] == "DenyOutsideEuRegions")
    region["NotAction"].remove("iam:*")
    denied = evaluate(list_roles, reader, guardrails=[Policy("guardrails", broken)])
    assert denied.by == ("guardrails/DenyOutsideEuRegions",)


def test_the_task_may_use_the_exports_key_but_only_through_s3():
    """With a customer managed key, S3 needs kms:GenerateDataKey to store an export and kms:Decrypt to read it."""
    key = "arn:aws:kms:eu-west-1:123456789012:key/1111aaaa-2222-bbbb-3333-cccc4444dddd"
    through_s3 = {**BASE, "kms:ViaService": "s3.eu-west-1.amazonaws.com"}
    for action in ("kms:GenerateDataKey", "kms:Decrypt"):
        assert decide(Request(action, key, ROLE, through_s3)), action
        assert not decide(Request(action, key, ROLE, BASE)), action  # not directly, outside S3
        assert not decide(Request(action, key.replace("1111", "9999"), ROLE, through_s3)), action
    assert not decide(Request("kms:ScheduleKeyDeletion", key, ROLE, through_s3))


def test_unknown_operator_is_an_error_not_a_silent_pass():
    with pytest.raises(ValueError):
        conditions_hold({"StringEqualz": {"a": "b"}}, Request("x:Y", "*", ALICE, {"a": "b"}))


def test_permissions_boundary_caps_identity_policy():
    d = evaluate(Request("ec2:RunInstances", "*"), [pol(allow("ec2:*"))], boundary=pol(allow("s3:*"), name="b"))
    assert not d and "boundary" in d.reason


def test_guardrail_must_allow_and_its_deny_wins():
    g = pol(allow("s3:*"), name="g")
    assert not evaluate(Request("sqs:SendMessage", "*"), [pol(allow("sqs:*"))], guardrails=[g])
    assert evaluate(Request("s3:GetObject", "*"), [pol(allow("s3:*"))], guardrails=[g])


def test_resource_policy_alone_can_allow_a_named_principal():
    bucket = pol({"Effect": "Allow", "Principal": {"AWS": ALICE}, "Action": "s3:GetObject",
                  "Resource": "arn:aws:s3:::shared/*"}, name="bucket")
    assert evaluate(Request("s3:GetObject", "arn:aws:s3:::shared/a", ALICE), [], resource=[bucket])
    bob = "arn:aws:iam::123456789012:user/bob"
    assert not evaluate(Request("s3:GetObject", "arn:aws:s3:::shared/a", bob), [], resource=[bucket])


def test_session_policy_narrows_an_assumed_role():
    d = evaluate(Request("s3:PutObject", "arn:aws:s3:::b/k"), [pol(allow("s3:*"))],
                 session=pol(allow("s3:GetObject"), name="session"))
    assert not d and "session" in d.reason
