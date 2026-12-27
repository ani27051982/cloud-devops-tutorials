# IAM and service accounts on Google Cloud: allow and deny policies, conditions, and deploying from GitHub with no key

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/gcp--cloud-gcp-01-iam-and-service-accounts.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/gcp.yml)

Author: Animesh Kumar Dubey

> Python 3.13, google-auth 2.63.7, cryptography 51.0.1, pytest 9.2.0. No Google Cloud project: decisions come from a model of IAM's evaluation order, and the workload identity federation flow runs the real google-auth code against local stand-ins for STS and IAM Credentials. `make test` from inside this folder (73 unit and regression tests, 9 integration tests, a few seconds).

Leads to every other GCP lesson, which run as the service accounts defined here. Equivalents: [aws/01-iam-least-privilege](../../aws/01-iam-least-privilege/), [azure/01-managed-identity](../../azure/01-managed-identity/). Related in engineering-tutorials: [system-design/scalability/stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (no key files on disk is part of being replaceable).

![A GitHub Actions job's OIDC token goes to STS, where the provider's attribute condition checks the owner and branch and maps attribute.repository; the federated identity then impersonates orders-deployer, which is bound for one repository and may act as orders-api. Attached service accounts and groups are checked against the deny policy first (no export deletes, no service account keys), then against allow bindings on the project, the bucket and service accounts, with conditions on resource name and time](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
flowchart LR
  R["request: principal, permission, resource"] --> D{"deny rule matches?<br/>(principal, permission, condition, no exception)"}
  D -- yes --> X[DENY]
  D -- no --> A{"allow binding on the resource<br/>or an ancestor grants it,<br/>member matches, condition true?"}
  A -- yes --> OK[ALLOW]
  A -- no --> X
  GH["GitHub OIDC token"] -- "STS: attributeCondition" --> F["federated principal<br/>attribute.repository=acme/orders"]
  F -- "generateAccessToken<br/>(roles/iam.workloadIdentityUser on orders-deployer)" --> T["short-lived access token"]
```

## The problem

The first draft (`policies/first-draft.json`, `policies/service-accounts.json`, `wif/first-draft-provider.json`) worked on day one and failed review with 17 findings:

- **Basic roles.** `roles/editor` on the API's service account and on the default Compute Engine service account; `roles/owner` for a person. The API could pull from the worker's subscription and publish to the payments topic.
- **Public read.** `allAuthenticatedUsers` (anyone with any Google account) could read every export.
- **Keys.** A JSON key for the deployer in a GitHub secret, and a user-managed key on the API's account: long-lived credentials that leak.
- **Impersonation at project level.** `serviceAccountTokenCreator` and `workloadIdentityUser` on the project apply to *every* service account in it.
- **A pool open to all of GitHub.** No attribute condition on the provider and the whole pool bound to the deployer: any repository on GitHub, including a stranger's, could get a deployer token. The integration test `test_first_draft_lets_any_repository_deploy` shows it.
- Smaller ones: a conditional binding in a version 1 policy (refused by the API), a condition without a title, a role bound twice, a role name that does not exist.

Under the first draft, 9 of the 16 scenarios in `policies/scenarios.json` get the wrong answer.

## When to use it and when not to

**Use these patterns when**

- Workloads run on Google Cloud: attach a dedicated service account to each (Cloud Run service, job, function) and grant predefined roles on the narrowest resource.
- Something outside Google Cloud needs access (CI, another cloud, on-premises): workload identity federation instead of a key.
- A rule must hold whatever anyone grants later (no keys, no deletes of exports): a deny policy.

**Do not use them when**

- A permission must vary per request beyond what conditions express (tenant data inside one table): enforce it in the application.
- Many principals need the same role: grant a group, not each person; and prefer organisation-level constraints (`iam.disableServiceAccountKeyCreation`) where they exist over per-project deny rules.

## Requirements

**Functional (`policies/scenarios.json`)**

- orders-api publishes only to `order-*` topics, reads and writes Firestore, writes logs and traces.
- orders-worker consumes order events and creates export objects; nobody but on-call deletes exports, and on-call only until the grant expires.
- Finance analysts read only `finance/` exports.
- Only `main` of `acme/orders` deploys, through orders-deployer, which may act as orders-api and nothing else.

**Non-functional (`gcpiam_lesson/checks.py`)**

- No basic roles (owner, editor), no `allUsers`/`allAuthenticatedUsers`, no default service accounts, no user-managed keys.
- Impersonation roles granted on a service account, never on the project; conditions titled, in version 3 policies, and evaluable.
- The provider pins the repository owner (by id) and branch, and maps `attribute.repository` so bindings can name one repository.

## How it works

**Evaluation order** (`gcpiam_lesson/access.py`). Deny rules first: a rule applies when its denied principals cover the caller, no exception principal does, the permission (in the `service.googleapis.com/resource.verb` form deny policies use) matches, and its condition is not false. Then allow bindings on the resource and every ancestor it sits `within` (project, bucket, service account). A binding grants when its role includes the permission, a member covers the caller (user, group, domain, service account, `principalSet://` of a pool or an attribute), and its condition evaluates true.

**Conditions** (`gcpiam_lesson/cel.py`) are a subset of CEL: names like `request.time` and `resource.name`, comparisons, `&&`, `||`, `!`, `in`, `startsWith`, `endsWith`, `contains`, `resource.matchTag()`, `resource.hasTagKey()` and `timestamp()`. Anything outside the subset raises, and the caller treats that as "does not grant" (allow) and "still denies" (deny), never as true.

```json
{"role": "roles/storage.objectAdmin", "members": ["group:orders-oncall@acme.example"],
 "condition": {"title": "incident access until 2027",
               "expression": "request.time < timestamp(\"2027-01-01T00:00:00Z\")"}}
```

A deny policy is attached to a project, folder or organisation, never to a bucket, and its condition may only test the resource's tags; the API refuses `resource.name` or `request.time` there (GI011). So the exports bucket carries the tag `orders-prod/data: exports`, its objects inherit it, and the deny rule says `resource.matchTag("orders-prod/data", "exports")`.

**Deploying from GitHub with no key** (`wif/`). The job's OIDC token is exchanged at STS for a federated token if the provider's `attributeCondition` holds (`assertion.repository_owner_id == "4711" && assertion.ref == "refs/heads/main"`); the federated identity carries `attribute.repository`. The deployer service account grants `roles/iam.workloadIdentityUser` only to `principalSet://.../attribute.repository/acme/orders`, so another repository of the same owner passes STS and is refused at impersonation. `wif/credential-config.json` is what the job's `google-github-actions/auth` step produces: it holds no secret.

## Run it

```bash
make check          # lesson documents: no problems
make check DRAFT=1  # the first draft's 17 findings
make decide         # each scenario's decision and what decided it
make test
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_gcp_iam_cel.py` | unit | 13 condition expressions including precedence, timestamps and tags; 15 unsupported or malformed ones raise instead of returning false |
| `tests/unit/test_gcp_iam_access.py` | unit | all 16 scenarios; deny wins over a broad allow; unevaluable conditions fail closed both ways; the deny rule follows the bucket's tag; 14 member-matching cases (groups, domains, deny-policy identifiers, pool attributes); role permissions; deny permission names |
| `tests/unit/test_gcp_iam_checks.py` | unit | lesson documents clean; the first draft hits 10 of the 11 policy rules, both service account rules and two provider rules; a deny condition on anything but tags is reported; custom roles and conditional duplicates allowed |
| `tests/regression/test_gcp_iam_report.py` | regression | the first draft's findings; every scenario's decision under both drafts |
| `tests/integration/test_gcp_iam_federation.py` | integration | google-auth's `identity_pool.Credentials` end to end over TLS: `acme/orders` on main gets a deployer token; `acme/website` passes STS and is refused at impersonation; another owner, a feature branch, an expired token, a wrong signature and a wrong audience are refused at STS; the first draft gives a stranger's repository a token |

**What a model cannot show.** The full role catalogue (the lesson lists the roles it uses), organisation policy constraints, IAM's propagation delay (bindings take effect within minutes, not instantly), and Policy Troubleshooter's view. Before relying on a change, run `gcloud policy-intelligence troubleshoot-policy iam` against the real project.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| Workload can do far more than it needs | GI001, the editor scenarios in `decisions.json` | predefined roles per service, on the narrowest resource |
| Data public to any Google account | GI002 | remove `allUsers`/`allAuthenticatedUsers`; public access prevention on the bucket |
| Leaked key | SA001 | attach service accounts; federation for CI; deny `serviceAccountKeys.create` |
| One service account can become all of them | GI003 | grant actAs and token creation on the one account |
| Any repository can deploy | WI002, GI008, `test_first_draft_lets_any_repository_deploy` | attribute condition on owner id and ref; bind `attribute.repository/<owner>/<repo>` |
| A grant that should have expired still works | the 2027 scenario | time conditions on temporary access |
| Conditional binding refused by `setIamPolicy` | GI004 | send `version: 3` with the etag you read |
| Deny policy refused by the API | GI011 | tag the resource and test the tag with `resource.matchTag` |

## Real-world notes

- **Read-modify-write with etags.** `getIamPolicy` returns an etag; `setIamPolicy` with that etag fails if someone else changed the policy meanwhile. Terraform's `google_*_iam_member` resources add one binding without replacing the rest; `*_iam_policy` replaces the whole policy and is the one that removes other teams' grants.
- **Owner id, not owner name.** Pin `repository_owner_id`: an organisation name can be renamed and re-registered by someone else.
- **Recommender.** IAM role recommendations (from 90 days of usage) are the practical way to shrink existing broad grants.
- **Short-lived tokens.** Federated and impersonated tokens last an hour by default; nothing needs rotating.
