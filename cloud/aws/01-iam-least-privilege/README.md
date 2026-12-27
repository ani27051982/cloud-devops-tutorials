# IAM least privilege: a policy evaluator, a linter, and the orders task role checked against Moto

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/aws--cloud-aws-01-iam-least-privilege.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/aws.yml)

Author: Animesh Kumar Dubey

> Python 3.13, boto3 1.45.3, Moto 5.2.7 (`motoserver/moto:5.2.7` in Docker), pytest 9.2.0. No AWS account. `make test` from inside this folder (about 10 s: 67 unit and regression tests, 4 integration tests).

Builds on nothing; the next lessons reuse it: [02-s3](../02-s3/) checks its bucket policy with this evaluator, [06-ecs-fargate](../06-ecs-fargate/) gives the task the policy written here. Same idea on the other clouds: [azure/01-managed-identity](../../azure/01-managed-identity/), [gcp/01-iam-and-service-accounts](../../gcp/01-iam-and-service-accounts/). Related in engineering-tutorials: [system-design/architectures/microservices-vs-modular-monolith](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/architectures/microservices-vs-modular-monolith) (one role per service is one of the costs of splitting).

![IAM least privilege: the orders task and GitHub Actions assume roles through STS; every signed request is checked for an explicit deny, then guardrails, then the identity policy, then the permissions boundary; allowed requests reach the orders table (own tenant keys only), the exports prefix (SSE-KMS uploads only) and one SNS topic](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) by `tools/render_diagrams.py` ([SVG](docs/architecture.svg)). The same flow as text:*

```mermaid
flowchart LR
  T[orders task<br/>ECS task role] -->|AssumeRole| STS[STS<br/>trust policy]
  CI[GitHub Actions<br/>OIDC token] -->|AssumeRoleWithWebIdentity| STS
  STS -->|temporary credentials| R[signed request]
  R --> D{explicit Deny<br/>anywhere?}
  D -->|yes| X[denied]
  D -->|no| G{every guardrail<br/>allows?}
  G -->|no| X
  G -->|yes| I{identity policy<br/>allows?}
  I -->|no| X
  I -->|yes| B{boundary<br/>allows?}
  B -->|no| X
  B -->|yes| OK[allowed]
```

## The problem

The fastest way to make a deploy work is `"Action": "*", "Resource": "*"`. It stays that way for years: the role an attacker lands on usually had far more than it used, which is why IAM Access Analyzer has a whole finding type for unused permissions. The orders service needs **8 calls** (`GetItem`, `PutItem`, `UpdateItem`, `Query` on one table, `PutObject`/`GetObject` under one prefix, `Publish` to one topic, `GetParameter` under one path). An admin role gives it every one of AWS's more than 15,000 actions, including `iam:CreateUser`, `kms:ScheduleKeyDeletion` and `dynamodb:DeleteTable`.

Writing the narrow policy is the easy half. The hard half is knowing what a policy actually allows: an explicit `Deny` in a guardrail, a permissions boundary that caps the role, conditions with set operators that are true when a key is missing, `NotAction` that allows services which do not exist yet. Clicking through the IAM policy simulator does not scale and does not run in CI. This lesson writes the AWS evaluation logic down as about 300 lines of Python, tests it against 19 scenarios, and checks the parts Moto can enforce against Moto.

## When to use it and when not to

**Use it when**

- Every workload has its own role (an ECS task role, a Lambda execution role, a CI deploy role) and you can list the calls it makes.
- You want policy changes reviewed like code: a decision table in a golden file turns "I widened a policy" into a visible diff of which requests flip.
- You run multiple tenants in one table or bucket and want the key prefix enforced by IAM (`dynamodb:LeadingKeys`), not only by your code.

**Do not use it (or not alone) when**

- You need the authoritative answer for a real account. AWS also evaluates resource policies across accounts, session tags, VPC endpoint policies, KMS key policies and SCPs at every OU level, and it matches a statement that names a role or an account against every session of it, where this evaluator compares whole ARNs; use IAM Access Analyzer's `ValidatePolicy` and `CheckNoNewAccess` and the policy simulator against the real account in CI.
- The call pattern is not known yet (a prototype). Start from an AWS managed policy for the service, turn on CloudTrail, and generate a policy from the last 90 days of activity with Access Analyzer before you go to production.
- Humans need access. People go through IAM Identity Center permission sets and short sessions; this lesson is about machine roles.

## Requirements

**Functional (what the evaluator implements and the tests check)**

- Order of evaluation: explicit `Deny` anywhere wins; every guardrail must allow; a resource policy naming the principal allows on its own; otherwise identity policy **and** boundary **and** session policy must allow; everything else is an implicit deny.
- `Action`/`NotAction` with case-insensitive wildcards; `Resource`/`NotResource` with case-sensitive wildcards; `Principal`/`NotPrincipal` in resource policies.
- Policy variables (`${aws:username}`, `${aws:PrincipalTag/tenant}`, `${*}`, defaults), substituted so a value cannot inject a wildcard; a missing variable makes the element not match.
- The documented condition operators except `BinaryEquals` (String, Numeric, Date, Bool, IpAddress, Arn, Null) with `IfExists`, `ForAnyValue:` and `ForAllValues:`, negated operators true on a missing key (but `ForAnyValue:` false there, negated or not), unknown operators rejected.
- A linter for seven review rules (`IAM001` to `IAM007`): whole-service actions, `Resource: *`, `NotAction`/`NotResource` with Allow, `iam:PassRole` without `iam:PassedToService`, missing Sids, the wrong `Version`, trust policies that any repository or account can use.

**Non-functional**

- Deterministic: the decision table is a golden file; any policy edit that changes a decision fails `make regression` until reviewed.
- Offline: unit and regression tests need nothing but Python (0.1 s). Integration needs Docker.
- Honest about the emulator: Moto enforces `Allow`/`Deny` on actions and resources once `INITIAL_NO_AUTH_ACTION_COUNT` is spent, but ignores `Condition` blocks. The differential test only uses statements without conditions; conditions are covered by the evaluator's unit tests.

## How it works

**The policies** (`policies/`). `orders-service.json` is the task role's identity policy, seven statements, every one with named actions and full ARNs:

```json
{"Sid": "OrdersTableOwnTenant", "Effect": "Allow",
 "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"],
 "Resource": ["arn:aws:dynamodb:eu-west-1:123456789012:table/orders",
              "arn:aws:dynamodb:eu-west-1:123456789012:table/orders/index/*"],
 "Condition": {"ForAllValues:StringLike": {"dynamodb:LeadingKeys": ["TENANT#${aws:PrincipalTag/tenant}#*"]},
               "Null": {"dynamodb:LeadingKeys": "false"}}}
```

`ForAllValues` alone is the classic trap: with **no** values (a `Scan` has no leading keys) it is vacuously true. The `Null: false` line demands the key be present. `ExportsWriteEncrypted` allows `s3:PutObject` only with `s3:x-amz-server-side-encryption = aws:kms`. With a customer managed key that is not enough: S3 encrypts and decrypts with the caller's own permissions, so `ExportsKeyThroughS3` adds `kms:GenerateDataKey` (upload) and `kms:Decrypt` (read) on that one key, and `kms:ViaService` keeps the role from using the key outside S3. The boundary must list the two actions too, or every upload fails with `AccessDenied`. `guardrails.json` plays an organisation SCP: deny plain HTTP (`aws:SecureTransport = false`), deny regions outside `eu-west-1` and `eu-central-1` (with `NotAction` for global services), deny unencrypted uploads. `permissions-boundary.json` caps anything the team creates to a short list of services (all of DynamoDB, SQS and CloudWatch Logs, single actions of S3, KMS, SNS and SSM) and denies `iam:*`. Two trust policies: ECS tasks only from this account (`aws:SourceAccount`, `aws:SourceArn`), and GitHub OIDC only for `repo:ani27051982/cloud-devops-tutorials:ref:refs/heads/main` with `aud = sts.amazonaws.com`. That `sub` is the format without ids. In a repository created, renamed or transferred after July 15, 2026, GitHub writes numeric ids into it (`repo:OWNER@OWNER_ID/REPO@REPO_ID:ref:refs/heads/main`), and this policy refuses the token until you add them: see [cicd/08-oidc-to-cloud](../../../cicd/08-oidc-to-cloud/).

**The evaluator** (`iam_policy/evaluator.py`). `evaluate(request, identity, boundary=, guardrails=, resource=, session=)` returns a `Decision(allowed, reason, by)` where `by` names the statements that decided (`guardrails/DenyPlainHttp`). Wildcards become anchored regular expressions; `substitute()` escapes values it puts into patterns, so a username of `*` matches only a literal `*`. Each condition operator is a comparison plus a "negated" flag, which gives the AWS rules for free: a negated operator on a missing key is true, `ForAllValues` on a missing key is true, `IfExists` on a missing key is true. `ForAnyValue` is the exception: with no value there is none that matches, so it is false.

**The scenarios** (`iam_policy/scenarios.py`, `make decisions`): 19 requests the task role makes or must not make. 7 are allowed, 12 denied:

| Scenario | Decision | Decided by |
|---|---|---|
| query own tenant (`TENANT#acme#CUSTOMER#42`) | allow | `orders-service/OrdersTableOwnTenant` |
| query another tenant | implicit deny | no statement matches `TENANT#globex#...` |
| get item without a key | implicit deny | the `Null` guard |
| upload export with SSE-S3 (`AES256`) | implicit deny | the condition wants `aws:kms` |
| upload export without encryption | explicit deny | `guardrails/DenyUnencryptedUploads` |
| read an export over plain http | explicit deny | `guardrails/DenyPlainHttp` |
| read an export from us-east-1 | explicit deny | `guardrails/DenyOutsideEuRegions` |
| create an IAM user | explicit deny | `permissions-boundary/NeverIdentityAdmin` |

The full table is `tests/regression/golden/decisions.json`.

**The linter** (`iam_policy/lint.py`). `policies/bad/orders-admin.json` is the policy most services start with; it trips five rules at once (`IAM001` `dynamodb:*`, `IAM002` `Resource: *`, `IAM003` `NotAction`, `IAM004` `iam:PassRole` on `*`, `IAM005` a statement without `Sid`). `policies/bad/trust-any-repo.json` trusts `repo:*`: any GitHub repository in the world could assume it.

**Against Moto** (`tests/integration`). Every lesson policy is sent to `iam:CreatePolicy`/`CreateRole`, whose validator rejects what AWS rejects (`"Effect": "Permit"` gives `MalformedPolicyDocument`). STS `AssumeRole` returns `ASIA...` credentials whose caller identity is `assumed-role/orders-task/task-7f3a`. Then a second Moto starts with `INITIAL_NO_AUTH_ACTION_COUNT=6`: six bootstrap calls create the bucket, two objects, a user, its keys and its policy; from the seventh call on Moto checks every request. The test sends four S3 calls with the user's keys and asserts Moto's answer equals the evaluator's for each.

## Run it

```bash
make setup PYTHON=/path/to/venv/bin/python    # boto3 and the test harness
make decisions                                # the 19 decisions with reasons
make test                                     # unit, regression and integration (Docker)
make moto-up && export MOTO_ENDPOINT=http://127.0.0.1:5000   # optional: reuse one Moto
make golden                                   # after a deliberate policy change
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_aws_iam_evaluator.py` | unit | the 19 scenarios; deny beats allow; action case-insensitivity; `NotAction` allows unknown future services; variables cannot inject wildcards, in resources and in ARN conditions; 16 condition operator cases; `ForAllValues` and `ForAnyValue` on a missing key; the region guardrail spares global services; the exports key works only through S3; boundary, guardrail, resource and session policy rules |
| `tests/unit/test_aws_iam_lint.py` | unit | the service and trust policies are clean; the admin policy trips exactly IAM001-IAM005; any-repo OIDC trust and cross-account trust without `sts:ExternalId` are caught |
| `tests/regression/test_aws_iam_decisions.py` | regression | the decision table and the admin policy's lint report do not change unnoticed |
| `tests/integration/test_aws_iam_moto.py` | integration | IAM accepts every lesson policy and rejects a malformed one; STS issues assumed-role credentials with a permissions boundary attached; Moto's enforcement agrees with the evaluator on four S3 calls |

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| `ForAllValues` without a `Null` guard lets a `Scan` through | `test_for_all_values_is_true_when_the_key_is_missing` | always pair `ForAllValues:` with `"Null": {"key": "false"}` |
| `Allow` + `NotAction` grants services launched after the policy was written | `test_not_action_allows_everything_else_including_future_actions` (`bedrock:InvokeModel` allowed) | use `NotAction` only with `Deny` (as the region guardrail does) |
| A guardrail denies a global service (IAM, STS, CloudFront live in us-east-1) | `test_the_region_guardrail_leaves_global_services_alone`: the region guardrail lists them in `NotAction`; without `iam:*` there every IAM call is denied | exempt global services explicitly |
| `iam:PassRole` on `*` lets the role hand an admin role to a new Lambda: privilege escalation | lint rule IAM004 | list role ARNs and add `iam:PassedToService` |
| GitHub OIDC trust with `sub: repo:*` or no `aud`: any repository can deploy to your account | `trust-any-repo.json`, IAM007 | pin `sub` to the repository and branch or environment, `aud` to `sts.amazonaws.com` |
| A typo in a condition operator (`StringEqualz`) | AWS rejects it at write time; the evaluator raises instead of passing | validate before deploy (`iam:CreatePolicy` in Moto, Access Analyzer in AWS) |
| Policies drift from what the service does | the golden decision table changes | review the diff; generate policies from CloudTrail with Access Analyzer |

## Real-world notes

- **Size limits shape design.** A managed policy is at most 6,144 characters (whitespace excluded), a role at most 20 managed policies by default (25 on request) and 10,240 characters of inline policy. Teams hit them with per-tenant statements; use tags and variables (`${aws:PrincipalTag/tenant}`) instead of one statement per tenant.
- **Boundaries enable delegation.** A platform team lets product teams create their own roles only if they attach the boundary (`iam:PermissionsBoundary` condition on `iam:CreateRole`). The boundary is a ceiling; it grants nothing, which is why the linter treats it differently.
- **SCPs are coarse and global.** They apply to every principal in the account, including the root user of member accounts, and they do not grant. Keep them to a short list of "never": leave the organisation, disable CloudTrail, use other regions, turn off encryption.
- **Access Analyzer in CI.** `aws accessanalyzer check-no-new-access` compares a changed policy with the deployed one and fails the pull request when it grants more; `validate-policy` runs more than 100 checks, among them `iam:PassRole` on `*`, a missing `Version` and a GitHub trust without a repository condition; its warnings for `NotAction` cover special cases (`iam:PassRole`, creating service-linked roles, tag conditions), not every `Allow` with `NotAction`, which is why a team keeps a linter like this one next to it. Both need an account, so they run in the deploy pipeline, not in this repository's CI.
- **Credentials should expire.** Roles give 15-minute to 12-hour credentials; long-lived access keys (like the Moto test user's) are for emulators only. CI should use OIDC (the trust policy above), never stored keys.
