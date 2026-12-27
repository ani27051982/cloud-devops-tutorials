# OIDC to cloud: deploy to AWS, Azure and GCP with short-lived credentials and no stored keys

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/cicd--cicd-08-oidc-to-cloud.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/cicd.yml)

Author: Animesh Kumar Dubey

> aws-actions/configure-aws-credentials@v6, azure/login@v3, google-github-actions/auth@v3 and setup-gcloud@v3, actionlint 1.7.10, Python 3.13. No cloud account needed: nothing here calls AWS, Azure or GCP. From this folder: `make test`; `make check` runs the policy checker on the good settings, `make bad` on every bad one.

Builds on [01-actions-anatomy](../01-actions-anatomy/) (permissions per job) and [05-build-scan-push](../05-build-scan-push/) (only the job that needs to write gets a write permission). Previous: [07-gitops-argocd](../07-gitops-argocd/). Section index: [cicd/](../). Related: [SQL security](https://github.com/ani27051982/engineering-tutorials/tree/main/databases/sql/security) (least privilege and narrow grants, the same rule applied to a database).

![The deploy job, in the production environment and with id-token write, asks GitHub for a signed OIDC token; AWS checks it against the role's trust policy, Azure against a federated credential, GCP against the pool provider's condition and the service account's IAM binding; each one that matches returns short-lived credentials](docs/architecture.png)

*Rendered by `tools/render_diagrams.py` from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)).*

```mermaid
flowchart LR
  J[job deploy<br/>environment: production<br/>id-token: write] -->|request| T[OIDC token<br/>iss, sub, aud, repository]
  T --> A{AWS trust policy<br/>StringEquals aud, sub}
  T --> Z{Azure federated credential<br/>issuer, subject, audience}
  T --> G{GCP provider condition<br/>+ IAM binding}
  A -->|allow| S[STS session]
  Z -->|allow| E[Entra ID token]
  G -->|allow| K[service account token]
```

The example workflows are [workflows/aws-deploy.yml](workflows/aws-deploy.yml), [workflows/azure-deploy.yml](workflows/azure-deploy.yml) and [workflows/gcp-deploy.yml](workflows/gcp-deploy.yml); they never run on this repository.

## The problem

The old way to deploy from CI is a long-lived key in a repository secret: an AWS access key, an Azure client secret, a GCP service account JSON file. Such a key works from anywhere, for anyone who has a copy, until someone rotates it, and rotation is a manual job that is easy to skip. It also leaks in the usual ways: a debug step that prints the environment, a fork that exfiltrates it, a laptop that had it for testing.

OpenID Connect removes the stored key. GitHub signs a short token that says which repository, branch or environment and which workflow is asking. The cloud trusts GitHub's issuer, checks the claims against rules you wrote, and hands back credentials that expire within hours. The risk moves from "who has the key" to "do the rules admit the right tokens only", and that is the part people get wrong: a `repo:example-org/*` pattern or a missing condition on `sub` lets other repositories, or a pull request, deploy to production.

## When to use it and when not to

Use OIDC for every deploy or cloud call from GitHub Actions to AWS, Azure or GCP, and for anything else that accepts GitHub's tokens (HashiCorp Vault, PyPI trusted publishing, many SaaS APIs). Tie the trust to an **environment** with protection rules, so the token for production is issued only after the environment's reviewers and branch rules agree.

**Do not** grant `id-token: write` at the workflow level or to jobs that only build or test: any step in such a job can request a token. Do not use a repository-wide or organization-wide `sub` pattern to "save setting up a role per repository". If the cloud side cannot express what you need, use one role per repository and environment rather than a wider pattern.

## Requirements

**Functional**

- Each workflow deploys from the `production` environment with credentials from OIDC; the identifiers (role ARN, client and tenant IDs, provider name) come from `vars.*`, not secrets.
- Each cloud's trust setting admits exactly one subject: `repo:example-org/orders:environment:production`.
- `scripts/oidc_policy.py` says, for a trust setting and a set of token claims, which tokens each cloud would accept, and names the mistakes in the setting.

**Non-functional**

- Workflow permissions default to `contents: read`; only the `deploy` job has `id-token: write`.
- No `secrets.*` in any workflow and no long-lived key inputs on the login actions.
- One deploy per cloud at a time (`concurrency` without cancelling a running deploy). While one runs, only the newest waiting deploy is kept, so a commit in between may never be deployed on its own ([01-actions-anatomy](../01-actions-anatomy/) explains the rule).
- The checker refuses (raises) on any operator, key or expression it does not model, instead of guessing.

## How it works

**The token.** A job with `permissions: id-token: write` can ask GitHub's token service for a JWT. The login action requests it with the audience its cloud expects, sends it to the cloud's token exchange, and exports the short-lived credentials. The claims that matter:

| Claim | Example | Notes |
|---|---|---|
| `iss` | `https://token.actions.githubusercontent.com` | GitHub's issuer; each cloud is configured to trust it |
| `aud` | `sts.amazonaws.com`, `api://AzureADTokenExchange`, `https://iam.googleapis.com/projects/.../providers/orders` | set by the login action, checked by the cloud |
| `sub` | `repo:example-org/orders:environment:production` | an environment wins; otherwise `repo:R:pull_request` for pull requests, `repo:R:ref:refs/heads/main` for a branch; newer repositories have ids in `R`, see below |
| `repository`, `repository_owner`, `environment`, `ref`, `event_name`, `job_workflow_ref` | | also in the token; GCP can use them, AWS trust policies here use `sub` and `aud` |

**Check which `sub` format your repository has.** In a repository created, renamed or transferred after July 15, 2026, GitHub writes the owner's and the repository's numeric ids into `sub`: `repo:example-org@123456/orders@456789:environment:production` ([GitHub's reference](https://docs.github.com/en/actions/reference/security/oidc#immutable-subject-claims)). The files here use the older format without ids, which existing repositories keep until they opt in. For a newer repository put its own ids into the AWS and Azure settings, or they refuse every token. The GCP condition compares `assertion.repository`, so it accepts both.

`oidc_policy.workflow_sub()` reads a job's `environment` and returns the `sub` its token will carry, so the tests check that each workflow and its cloud agree.

**AWS** ([policies/aws/trust-policy.json](policies/aws/trust-policy.json)): the role trusts the OIDC provider `token.actions.githubusercontent.com` for `sts:AssumeRoleWithWebIdentity`, with

```json
"StringEquals": {
  "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
  "token.actions.githubusercontent.com:sub": "repo:example-org/orders:environment:production"
}
```

`StringLike` would allow `*` and `?` globs; `StringEquals` compares literally, so a `*` in it matches nothing. The checker models Allow and Deny statements, `StringEquals`, `StringLike` and their `Not` forms, and list values (any of).

**Azure** ([policies/azure/federated-credential.json](policies/azure/federated-credential.json)): a federated identity credential on the app registration (or a user-assigned managed identity). Entra ID compares `issuer` and `subject` with the token **exactly** and requires `aud` to be one of `audiences`; there are no wildcards, so you add one credential per environment or branch.

**GCP** ([policies/gcp/provider.yaml](policies/gcp/provider.yaml), [policies/gcp/iam-binding.yaml](policies/gcp/iam-binding.yaml)): a Workload Identity pool provider checks the issuer and audience, then evaluates its `attributeCondition` (a CEL expression over `assertion.*`):

```yaml
attributeCondition: assertion.repository == 'example-org/orders' && assertion.environment == 'production'
```

It maps claims to attributes (`attribute.repository`), and the service account's IAM policy grants `roles/iam.workloadIdentityUser` to `principalSet://.../attribute.repository/example-org/orders`. The checker evaluates a CEL subset (`==`, `!=`, `&&`, `||`, `!`, parentheses, `startsWith`) with CEL's rules for a missing claim: it is an error, `||` and `&&` absorb the error when the other side decides, and a condition that still ends in an error rejects the token.

**Fixture tokens** ([claims/](claims/)): the production deploy, a push to `main` without an environment, a pull request, the staging environment, another repository in the same organization, a repository with the same name under another owner, and a production token requested with GitHub's default audience. The good settings admit only the first.

## Run it

| Target | What it does |
|---|---|
| `make test` / `unit` / `regression` / `golden` | the test levels |
| `make integration` | prints that there is nothing to run (no cloud calls) |
| `make lint` | actionlint and the repository rules on the three workflows |
| `make check` | the checker on the good settings, with every fixture token |
| `make bad` | the checker on every bad setting: its problems and what it admits |

Checking your own trust policy against a token:

```bash
python3 scripts/oidc_policy.py aws path/to/trust-policy.json claims/*.json
python3 scripts/oidc_policy.py gcp provider.yaml --binding iam-binding.yaml my-claims.json
```

Exit status 0 means no problems, 1 means the linter found some, 2 means a file could not be read.

## What the tests prove

| Level | File | Proves |
|---|---|---|
| unit | `tests/unit/test_c08_oidc.py` | actionlint is clean; the repository rules hold with `id-token: write` allowed on `deploy` only, and are flagged without that allowance; no `secrets.*` and no key inputs; each job's `sub` is admitted by its cloud's setting; the good settings lint clean and admit only `prod-deploy`; each of the 14 bad settings in [fixtures/bad-policies/cases.yaml](fixtures/bad-policies/cases.yaml) raises its message and admits exactly the listed tokens; GitHub's `sub` template, with and without ids; `StringLike` globs, list values, Deny over Allow, action wildcards, the wrong provider or action; unmodelled operators, keys and CEL raise; the GCP lint judges a condition by the tokens it admits (`\|\|`, `!=`), not by its spelling; CEL precedence, `startsWith` and missing claims; the GCP default audience and `allowedAudiences`; subject bindings and the role check; the command line's exit codes |
| regression | `tests/regression/test_c08_decisions.py` | the full allow or deny matrix and the linter's messages for every setting equal `golden/decision-matrix.json` |
| integration | none | the lesson makes no cloud calls |

## Failure modes

| What breaks | How it shows | Fix |
|---|---|---|
| No `id-token: write` on the job | the login action fails: it cannot request an OIDC token | add it to the deploy job only |
| Job has an environment, trust names a branch | AWS: `Not authorized to perform sts:AssumeRoleWithWebIdentity`; Azure: `AADSTS700213: No matching federated identity record found` | trust the environment subject; the checker flags branch subjects in Azure |
| `aud` mismatch | AWS: `Incorrect token audience`; Azure and GCP reject the token | use the login action's default audience, or set the same value on both sides |
| Wildcard in `StringEquals` or in an Azure subject | nothing can assume the role | `StringLike` with a narrow pattern, or one exact subject per credential |
| `repo:example-org/*` or no `sub` condition | any repository in the organization (or on GitHub) can deploy | one exact `sub`; the checker flags both |
| GCP provider without `attributeCondition` | the pool accepts any GitHub repository's token; only the binding stands between it and your resources | a condition that pins repository and environment |
| Pull request trusted | code from an unreviewed branch gets production credentials | never trust `repo:R:pull_request` for a deploy role |
| Repository created, renamed or transferred after July 15, 2026, trust setting without ids | AWS and Azure refuse the production deploy like any stranger | the `sub` with ids, `repo:example-org@123456/orders@456789:...` (unit test) |
| Custom `sub` template on the repository | every trust setting stops matching | update the settings to the new format before switching it on |

## Real-world notes

- A pull request from a fork gets a read-only token and cannot request `id-token: write`, but a pull request from a branch in the same repository can, which is why a trust rule must not admit `pull_request` for deploy roles.
- Names can be reused: if `example-org/orders` is deleted or renamed, someone may create a repository with that name. Numeric ids are not reused, which is why newer repositories have them in `sub`; an older repository can opt in to that format, and GCP conditions can check `assertion.repository_id`.
- Keep one role (AWS), one federated credential (Azure) or one service account binding (GCP) per repository and environment, with only the permissions that deploy needs. The trust rule decides who gets in; the role's permissions decide what they can do.
- Reusable deploy workflows can be pinned with the `job_workflow_ref` claim (in a customized `sub` for AWS and Azure, in the condition for GCP), so only your organization's reviewed deploy workflow can get credentials, whichever repository calls it.
- The same token works for anything that trusts GitHub's issuer: Vault's JWT auth, package registries' trusted publishing, and Kubernetes clusters configured with GitHub as an OIDC issuer.
