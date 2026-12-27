"""Unit tests for the OIDC lesson: the deploy workflows, the trust settings for each cloud, and the policy checker.

Author: Animesh Kumar Dubey

No test talks to a cloud. The checker models how AWS, Azure and GCP match a GitHub
token's claims; the tests pin which of the fixture tokens each trust setting admits.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
oidc = cicdkit.load_module(LESSON / "scripts" / "oidc_policy.py")
CLAIMS = {p.stem: json.loads(p.read_text()) for p in sorted((LESSON / "claims").glob("*.json"))}
BAD = LESSON / "fixtures" / "bad-policies"
CASES = yaml.safe_load((BAD / "cases.yaml").read_text())
REPO = "example-org/orders"
WORKFLOWS = {"aws": "aws-deploy.yml", "azure": "azure-deploy.yml", "gcp": "gcp-deploy.yml"}
GOOD = {"aws": oidc.load(LESSON / "policies" / "aws" / "trust-policy.json"),
        "azure": oidc.load(LESSON / "policies" / "azure" / "federated-credential.json"),
        "gcp": oidc.load(LESSON / "policies" / "gcp" / "provider.yaml")}
BINDING = oidc.load(LESSON / "policies" / "gcp" / "iam-binding.yaml")
LONG_LIVED_INPUTS = {"aws-access-key-id", "aws-secret-access-key", "creds", "client-secret", "credentials_json"}


def wf(cloud: str) -> dict:
    return cicdkit.load_workflow(LESSON / "workflows" / WORKFLOWS[cloud])


def admitted(cloud: str, policy: dict, binding: dict | None = None) -> list[str]:
    return sorted(name for name, claims in CLAIMS.items() if oidc.decide(cloud, policy, claims, binding))


# --- the workflows ----------------------------------------------------------------------
def test_actionlint_is_clean():
    out = cicdkit.actionlint_lesson(LESSON)
    assert out.returncode == 0, out.stdout + out.stderr


@pytest.mark.parametrize("cloud", WORKFLOWS)
def test_repository_rules_with_id_token_on_the_deploy_job_only(cloud):
    assert cicdkit.rule_problems(wf(cloud), allowed_writes={"deploy": {"id-token"}}) == []


@pytest.mark.parametrize("cloud", WORKFLOWS)
def test_id_token_is_granted_at_job_level_and_nowhere_else(cloud):
    w = wf(cloud)
    assert w["permissions"] == {"contents": "read"}, "the workflow default stays read-only"
    assert w["jobs"]["deploy"]["permissions"] == {"contents": "read", "id-token": "write"}
    assert cicdkit.rule_problems(w), "without the allowance the rule checker must flag id-token: write"


@pytest.mark.parametrize("cloud", WORKFLOWS)
def test_no_stored_secrets_and_no_long_lived_key_inputs(cloud):
    text = (LESSON / "workflows" / WORKFLOWS[cloud]).read_text()
    assert "secrets." not in text, "OIDC needs no secret; identifiers come from vars.*"
    for step in wf(cloud)["jobs"]["deploy"]["steps"]:
        assert not LONG_LIVED_INPUTS & set(step.get("with") or {}), step


@pytest.mark.parametrize("cloud", WORKFLOWS)
def test_deploy_runs_in_the_production_environment_without_overlap(cloud):
    w = wf(cloud)
    assert w["jobs"]["deploy"]["environment"] == "production"
    assert w["concurrency"] == {"group": f"deploy-{cloud}-production", "cancel-in-progress": False}
    assert "pull_request" not in cicdkit.triggers(w), "pull requests never reach a deploy job"


@pytest.mark.parametrize("cloud", WORKFLOWS)
def test_the_workflow_token_is_admitted_by_its_cloud(cloud):
    sub = oidc.workflow_sub(wf(cloud), "deploy", REPO)
    assert sub == "repo:example-org/orders:environment:production" == CLAIMS["prod-deploy"]["sub"]
    assert oidc.decide(cloud, GOOD[cloud], CLAIMS["prod-deploy"], BINDING)


def test_login_actions_are_the_oidc_ones():
    uses = {c: cicdkit.uses_of(wf(c)) for c in WORKFLOWS}
    assert "aws-actions/configure-aws-credentials@v6" in uses["aws"]
    assert "azure/login@v3" in uses["azure"]
    assert {"google-github-actions/auth@v3", "google-github-actions/setup-gcloud@v3"} <= set(uses["gcp"])


# --- the good trust settings -------------------------------------------------------------
@pytest.mark.parametrize("cloud", GOOD)
def test_good_settings_lint_clean_and_admit_only_the_production_deploy(cloud):
    assert oidc.lint(cloud, GOOD[cloud], BINDING) == []
    assert admitted(cloud, GOOD[cloud], BINDING) == ["prod-deploy"]


def test_aws_trust_policy_shape():
    st = GOOD["aws"]["Statement"][0]
    assert st["Principal"]["Federated"].endswith(":oidc-provider/token.actions.githubusercontent.com")
    assert st["Action"] == "sts:AssumeRoleWithWebIdentity"
    assert st["Condition"]["StringEquals"] == {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:example-org/orders:environment:production"}


# --- the bad trust settings --------------------------------------------------------------
BAD_CASES = [pytest.param(cloud, name, case, id=f"{cloud}-{name}")
             for cloud, files in CASES.items() for name, case in files.items()]


@pytest.mark.parametrize("cloud,name,case", BAD_CASES)
def test_each_bad_setting_is_flagged_and_admits_what_it_should(cloud, name, case):
    policy, binding = GOOD[cloud], BINDING
    loaded = oidc.load(BAD / cloud / name)
    if case.get("replaces") == "binding":
        binding = loaded
    else:
        policy = loaded
    problems = oidc.lint(cloud, policy, binding)
    assert any(case["message"] in p for p in problems), problems
    assert admitted(cloud, policy, binding) == sorted(case["admits"])


def test_every_bad_file_has_a_case():
    on_disk = {(p.parent.name, p.name) for p in BAD.glob("*/*") if p.suffix in (".json", ".yaml")}
    assert on_disk == {(c, n) for c, files in CASES.items() for n in files}


# --- the checker's matching rules ---------------------------------------------------------
@pytest.mark.parametrize("environment,event,ref,sub", [
    ("production", "push", "refs/heads/main", "repo:o/r:environment:production"),
    (None, "push", "refs/heads/main", "repo:o/r:ref:refs/heads/main"),
    (None, "push", "refs/tags/v1.2.0", "repo:o/r:ref:refs/tags/v1.2.0"),
    (None, "pull_request", "refs/pull/7/merge", "repo:o/r:pull_request"),
    ("staging", "pull_request", "refs/pull/7/merge", "repo:o/r:environment:staging"),
    ("prod:eu", "push", "refs/heads/main", "repo:o/r:environment:prod%3Aeu"),       # a colon in the name is escaped
])
def test_expected_sub_follows_githubs_default_template(environment, event, ref, sub):
    assert oidc.expected_sub("o/r", environment=environment, event=event, ref=ref) == sub


def test_a_repository_with_immutable_subjects_needs_the_ids_in_the_trust_setting():
    """Repositories created, renamed or transferred after July 15, 2026 have owner and repository ids in sub."""
    sub = oidc.expected_sub("example-org@123456/orders@456789", environment="production")
    assert sub == "repo:example-org@123456/orders@456789:environment:production"
    token = dict(CLAIMS["prod-deploy"], sub=sub)
    assert not oidc.decide("aws", GOOD["aws"], token)
    assert not oidc.decide("azure", GOOD["azure"], token)
    assert oidc.decide("gcp", GOOD["gcp"], token, BINDING), "the GCP condition reads repository and environment, not sub"

    azure = dict(GOOD["azure"], subject=sub)
    aws = json.loads(json.dumps(GOOD["aws"]))
    aws["Statement"][0]["Condition"]["StringEquals"]["token.actions.githubusercontent.com:sub"] = sub
    for cloud, policy in (("aws", aws), ("azure", azure)):
        assert oidc.lint(cloud, policy) == [] and oidc.decide(cloud, policy, token)
        assert not oidc.decide(cloud, policy, CLAIMS["prod-deploy"]), "a new owner of the name has other ids"


def test_workflow_sub_reads_an_environment_mapping():
    w = {"jobs": {"d": {"environment": {"name": "production", "url": "https://example.com"}}}}
    assert oidc.workflow_sub(w, "d", "o/r") == "repo:o/r:environment:production"


def aws_policy(effect="Allow", **condition):
    return {"Statement": [{"Effect": effect, "Action": "sts:AssumeRoleWithWebIdentity",
                           "Principal": {"Federated": "arn:aws:iam::1:oidc-provider/token.actions.githubusercontent.com"},
                           "Condition": condition}]}


def test_aws_stringlike_globs_and_any_of_lists():
    prod = CLAIMS["prod-deploy"]
    key = "token.actions.githubusercontent.com:sub"
    assert oidc.aws_allows(aws_policy(StringLike={key: "repo:example-org/orders:environment:prod?ction"}), prod)
    assert not oidc.aws_allows(aws_policy(StringLike={key: "repo:example-org/orders:environment:prod"}), prod)
    assert oidc.aws_allows(aws_policy(StringEquals={key: ["repo:x/y:pull_request", prod["sub"]]}), prod)


@pytest.mark.parametrize("pattern,message", [
    ("repo:example-org/orders:*", "admits every branch, tag, pull request and environment"),
    ("repo:example-org/orders:ref:refs/heads/*", "is a wildcard: it admits more than one branch, tag or environment"),
    ("repo:example-org@*/orders@*:environment:production", "spans repositories"),
])
def test_aws_lint_names_what_a_wildcard_opens(pattern, message):
    policy = aws_policy(StringEquals={"token.actions.githubusercontent.com:aud": "sts.amazonaws.com"},
                        StringLike={"token.actions.githubusercontent.com:sub": pattern})
    (problem,) = oidc.aws_lint(policy)
    assert message in problem


def test_aws_deny_wins_and_not_operators():
    key = "token.actions.githubusercontent.com:sub"
    policy = aws_policy(StringLike={key: "repo:example-org/*"})
    policy["Statement"] += aws_policy("Deny", StringLike={key: "*:pull_request"})["Statement"]
    assert oidc.aws_allows(policy, CLAIMS["main-no-environment"])
    assert not oidc.aws_allows(policy, CLAIMS["pull-request"])
    assert not oidc.aws_allows(aws_policy(StringNotLike={key: "repo:example-org/*"}), CLAIMS["prod-deploy"])


def test_aws_wrong_provider_or_action_never_matches():
    policy = aws_policy(StringEquals={"token.actions.githubusercontent.com:sub": CLAIMS["prod-deploy"]["sub"]})
    policy["Statement"][0]["Principal"]["Federated"] = "arn:aws:iam::1:oidc-provider/gitlab.com"
    assert not oidc.aws_allows(policy, CLAIMS["prod-deploy"])
    policy = aws_policy()
    policy["Statement"][0]["Action"] = "sts:AssumeRole"
    assert not oidc.aws_allows(policy, CLAIMS["prod-deploy"])


@pytest.mark.parametrize("action", ["sts:*", "*", "sts:Assume*", "STS:assumerolewithwebidentity", ["sts:TagSession", "sts:AssumeRole*"]])
def test_aws_action_wildcards_and_case(action):
    policy = {"Statement": GOOD["aws"]["Statement"] + aws_policy("Deny")["Statement"]}
    policy["Statement"][1]["Action"] = action
    assert not oidc.aws_allows(policy, CLAIMS["prod-deploy"]), "a Deny with a wildcard action still denies"


def test_aws_unmodelled_conditions_raise_rather_than_guess():
    with pytest.raises(oidc.PolicyError, match="operator"):
        oidc.aws_allows(aws_policy(ForAnyValueStringLike={"token.actions.githubusercontent.com:sub": "*"}),
                        CLAIMS["prod-deploy"])
    for change in ({"Principal": "*"}, {"NotAction": "sts:AssumeRole"}, {"NotPrincipal": {"Federated": "x"}}):
        policy = aws_policy()
        policy["Statement"][0].update(change)
        with pytest.raises(oidc.PolicyError, match="is not modelled"):
            oidc.aws_allows(policy, CLAIMS["prod-deploy"])
    with pytest.raises(oidc.PolicyError, match="condition key"):
        oidc.aws_allows(aws_policy(StringEquals={"token.actions.githubusercontent.com:repository": REPO}),
                        CLAIMS["prod-deploy"])


@pytest.mark.parametrize("expr,expected", [
    ("assertion.repository == 'example-org/orders'", True),
    ("assertion.repository != 'example-org/orders'", False),
    ("assertion.repository_owner == 'example-org' && assertion.environment == 'staging'", False),
    ("assertion.environment == 'staging' || assertion.environment == 'production'", True),
    ("!(assertion.event_name == 'pull_request')", True),
    ("assertion.ref.startsWith('refs/heads/') && assertion.repository == \"example-org/orders\"", True),
    ("assertion.ref.startsWith('refs/tags/')", False),
    ("false || assertion.repository == 'example-org/orders' && false", False),
    ("assertion.no_such_claim == 'x'", False),
    ("assertion.no_such_claim == 'x' || true", True),
    ("assertion.no_such_claim == 'x' && false", False),
    ("!(assertion.no_such_claim == 'x')", False),
])
def test_cel_subset(expr, expected):
    assert oidc.cel(expr, CLAIMS["prod-deploy"]) is expected


@pytest.mark.parametrize("expr", ["assertion.repository ==", "assertion.repository", "attribute.x == 'y'",
                                  "assertion.repository in ['a']", "(assertion.sub == 'x'",
                                  "assertion.sub == 'x' && assertion.ref"])
def test_cel_rejects_what_it_does_not_model(expr):
    with pytest.raises(oidc.PolicyError):
        oidc.cel_check(expr)


REPO_OPEN, ENV_OPEN = "does not pin assertion.repository", "does not pin assertion.environment"


@pytest.mark.parametrize("condition,open_claims", [
    ("assertion.repository == 'example-org/orders' && assertion.environment == 'production'", []),
    ("assertion.repository_id == '456789' && assertion.environment == 'production'", []),
    ("assertion.environment == 'production' && (assertion.repository == 'a/x' || assertion.repository == 'a/y')", []),
    ("assertion.repository == 'example-org/orders' || assertion.environment == 'production'", [REPO_OPEN, ENV_OPEN]),
    ("assertion.repository == 'example-org/orders' && assertion.environment != 'staging'", [ENV_OPEN]),
    ("assertion.repository != 'example-org/billing' && assertion.environment == 'production'", [REPO_OPEN]),
    ("assertion.repository.startsWith('example-org/') && assertion.environment == 'production'", [REPO_OPEN]),
    ("assertion.repository == 'example-org/orders' && assertion.environment == 'production' || true", [REPO_OPEN, ENV_OPEN]),
])
def test_gcp_lint_follows_the_condition_not_its_spelling(condition, open_claims):
    problems = oidc.gcp_lint(dict(GOOD["gcp"], attributeCondition=condition), BINDING)
    assert len(problems) == len(open_claims), problems
    for text, problem in zip(open_claims, problems):
        assert text in problem


def test_gcp_lint_refuses_a_condition_too_large_to_check():
    condition = " || ".join(f"assertion.claim{i} == 'v{i}'" for i in range(9))
    with pytest.raises(oidc.PolicyError, match="too many claims"):
        oidc.gcp_lint(dict(GOOD["gcp"], attributeCondition=condition), BINDING)


def test_gcp_audience_defaults_to_the_provider_resource_name():
    claims = dict(CLAIMS["prod-deploy"], aud="https://iam.googleapis.com/" + GOOD["gcp"]["name"])
    assert oidc.gcp_allows(GOOD["gcp"], BINDING, claims)
    provider = dict(GOOD["gcp"], oidc={"issuerUri": oidc.ISSUER, "allowedAudiences": ["orders-deploy"]})
    assert not oidc.gcp_allows(provider, BINDING, claims)
    assert oidc.gcp_allows(provider, BINDING, dict(claims, aud="orders-deploy"))


def test_gcp_subject_binding_and_wrong_role():
    pool = GOOD["gcp"]["name"].split("/providers/")[0]
    member = f"principal://iam.googleapis.com/{pool}/subject/{CLAIMS['prod-deploy']['sub']}"
    binding = {"bindings": [{"role": "roles/iam.workloadIdentityUser", "members": [member]}]}
    assert oidc.gcp_allows(GOOD["gcp"], binding, CLAIMS["prod-deploy"])
    binding["bindings"][0]["role"] = "roles/viewer"
    assert not oidc.gcp_allows(GOOD["gcp"], binding, CLAIMS["prod-deploy"])


# --- the command line --------------------------------------------------------------------
def run(*args):
    return subprocess.run([sys.executable, str(LESSON / "scripts" / "oidc_policy.py"), *map(str, args)],
                          capture_output=True, text=True, timeout=60)


def test_cli_exit_codes_and_table():
    good = run("aws", LESSON / "policies" / "aws" / "trust-policy.json", *sorted((LESSON / "claims").glob("*.json")))
    assert good.returncode == 0, good.stderr
    assert [line.split()[:2] for line in good.stdout.splitlines() if line.startswith("allow")] == [["allow", "prod-deploy"]]
    bad = run("aws", BAD / "aws" / "missing-sub.json")
    assert bad.returncode == 1 and "problem: " in bad.stdout
    assert run("azure", LESSON / "no-such-file.json").returncode == 2
    assert run("gcp", LESSON / "policies" / "gcp" / "provider.yaml").returncode == 2  # --binding is required
