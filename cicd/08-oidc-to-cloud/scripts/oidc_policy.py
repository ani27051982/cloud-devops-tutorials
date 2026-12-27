#!/usr/bin/env python3
"""Check GitHub OIDC trust settings for AWS, Azure and GCP offline: which tokens they admit, and what is wrong with them.

Author: Animesh Kumar Dubey

Each cloud decides whether a GitHub Actions token may become cloud credentials:

* AWS evaluates the role's trust policy: an Allow statement for the GitHub OIDC
  provider whose Condition block (StringEquals / StringLike / their Not forms on
  ``<provider>:aud`` and ``<provider>:sub``) holds, and no Deny statement that does.
* Azure compares a federated identity credential: the issuer and the subject must
  equal the token's ``iss`` and ``sub`` exactly, and ``aud`` must be one of the audiences.
* GCP checks the pool provider (issuer, audience, the CEL ``attributeCondition``),
  maps the token to attributes, then needs an IAM binding whose member names that
  identity (``principal://.../subject/...``) or a set it belongs to
  (``principalSet://.../attribute.NAME/VALUE`` or ``principalSet://.../*``).

This is a teaching model of those rules, not the clouds' code: it covers what the
lesson's files use, and raises ``PolicyError`` on anything else rather than guess.

Usage:
  oidc_policy.py aws   policies/aws/trust-policy.json claims/*.json
  oidc_policy.py azure policies/azure/federated-credential.json claims/*.json
  oidc_policy.py gcp   policies/gcp/provider.yaml --binding policies/gcp/iam-binding.yaml claims/*.json
Prints the problems the linter finds, then allow/deny for each claims file.
Exit status: 0 no problems, 1 problems found, 2 the input could not be read.
"""

from __future__ import annotations

import argparse
import fnmatch
import itertools
import json
import re
import sys
from pathlib import Path

import yaml

ISSUER = "https://token.actions.githubusercontent.com"
PROVIDER_HOST = "token.actions.githubusercontent.com"
AUDIENCE = {"aws": "sts.amazonaws.com", "azure": "api://AzureADTokenExchange"}
GCP_AUDIENCE_PREFIX = "https://iam.googleapis.com/"
WORKLOAD_IDENTITY_USER = "roles/iam.workloadIdentityUser"


class PolicyError(ValueError):
    """The input uses something this model does not understand."""


def load(path: Path | str):
    """Read a JSON or YAML file (YAML is a superset of JSON)."""
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The token's subject
# ---------------------------------------------------------------------------
def expected_sub(repo: str, *, environment: str | None = None, event: str = "push",
                 ref: str = "refs/heads/main") -> str:
    """GitHub's default ``sub``: the environment wins, then pull_request, then the ref.

    A repository created, renamed or transferred after July 15, 2026 has ids in it: pass ``repo`` as
    ``owner@owner_id/name@repository_id``.
    """
    if environment:
        return f"repo:{repo}:environment:{environment.replace(':', '%3A')}"
    if event in ("pull_request", "pull_request_target"):
        return f"repo:{repo}:pull_request"
    return f"repo:{repo}:ref:{ref}"


def workflow_sub(wf: dict, job: str, repo: str, ref: str = "refs/heads/main") -> str:
    """The ``sub`` a job of this workflow gets when it runs on a push to ``ref``."""
    env = wf["jobs"][job].get("environment")
    if isinstance(env, dict):
        env = env.get("name")
    return expected_sub(repo, environment=env, event="push", ref=ref)


def token(claims: dict, cloud: str, provider: dict | None = None) -> dict:
    """The claims with ``aud`` filled in the way that cloud's login action requests it."""
    out = dict(claims)
    if "aud" not in out:
        if cloud == "gcp":
            out["aud"] = GCP_AUDIENCE_PREFIX + (provider or {}).get("name", "")
        else:
            out["aud"] = AUDIENCE[cloud]
    return out


# ---------------------------------------------------------------------------
# AWS
# ---------------------------------------------------------------------------
def _values(v) -> list[str]:
    return [v] if isinstance(v, str) else list(v)


def _like(pattern: str, value: str) -> bool:
    """IAM StringLike: ``*`` any run of characters, ``?`` one character, case-sensitive."""
    return fnmatch.fnmatchcase(value, pattern.replace("[", "[[]"))


OPERATORS = {
    "StringEquals": lambda pats, v: v is not None and v in pats,
    "StringLike": lambda pats, v: v is not None and any(_like(p, v) for p in pats),
    "StringNotEquals": lambda pats, v: v is None or v not in pats,
    "StringNotLike": lambda pats, v: v is None or not any(_like(p, v) for p in pats),
}


def _statements(policy: dict) -> list[dict]:
    st = policy.get("Statement", [])
    st = [st] if isinstance(st, dict) else st
    for s in st:
        for key in ("NotPrincipal", "NotAction"):
            if key in s:
                raise PolicyError(f"{key} is not modelled")
        if isinstance(s.get("Principal"), str):
            raise PolicyError(f"Principal {s['Principal']!r} is not modelled (only the OIDC provider)")
    return st


def _federated(statement: dict) -> list[str]:
    fed = (statement.get("Principal") or {}).get("Federated", [])
    return _values(fed)


def _aws_conditions_hold(statement: dict, claims: dict) -> bool:
    for op, block in (statement.get("Condition") or {}).items():
        if op not in OPERATORS:
            raise PolicyError(f"condition operator {op} is not modelled")
        for key, pats in block.items():
            host, _, claim = key.partition(":")
            if host != PROVIDER_HOST or claim not in ("aud", "sub"):
                raise PolicyError(f"condition key {key} is not modelled (only {PROVIDER_HOST}:aud and :sub)")
            if not OPERATORS[op](_values(pats), claims.get(claim)):
                return False
    return True


def _aws_applies(statement: dict, claims: dict) -> bool:
    # IAM action names ignore case and may hold * and ?.
    if not any(_like(a.lower(), "sts:assumerolewithwebidentity") for a in _values(statement.get("Action", []))):
        return False
    if claims.get("iss") != ISSUER:
        return False
    if not any(f.endswith(f":oidc-provider/{PROVIDER_HOST}") for f in _federated(statement)):
        return False
    return _aws_conditions_hold(statement, claims)


def aws_allows(policy: dict, claims: dict) -> bool:
    claims = token(claims, "aws")
    matched = [s for s in _statements(policy) if _aws_applies(s, claims)]
    if any(s.get("Effect") == "Deny" for s in matched):
        return False
    return any(s.get("Effect") == "Allow" for s in matched)


def _sub_patterns(statement: dict) -> list[tuple[str, str]]:
    """(operator, pattern) for every positive condition on sub."""
    out = []
    for op in ("StringEquals", "StringLike"):
        for key, pats in ((statement.get("Condition") or {}).get(op) or {}).items():
            if key == f"{PROVIDER_HOST}:sub":
                out += [(op, p) for p in _values(pats)]
    return out


def _sub_problems(pattern: str, where: str) -> list[str]:
    problems = []
    m = re.match(r"^repo:([^:]*):(.*)$", pattern)
    if not m or "*" in m.group(1) or "?" in m.group(1):
        problems.append(f"{where}: sub pattern {pattern!r} spans repositories; name one repository")
    elif m.group(2) == "*":
        problems.append(f"{where}: sub pattern {pattern!r} admits every branch, tag, pull request and environment")
    elif "*" in m.group(2) or "?" in m.group(2):
        problems.append(f"{where}: sub pattern {pattern!r} is a wildcard: it admits more than one branch, tag or environment")
    elif m.group(2) == "pull_request":
        problems.append(f"{where}: sub {pattern!r} admits pull_request tokens, which run unreviewed code")
    return problems


def aws_lint(policy: dict) -> list[str]:
    problems = []
    for i, st in enumerate(_statements(policy)):
        where = st.get("Sid") or f"statement {i}"
        if st.get("Effect") != "Allow" or not any(PROVIDER_HOST in f for f in _federated(st)):
            continue
        cond = st.get("Condition") or {}
        aud = (cond.get("StringEquals") or {}).get(f"{PROVIDER_HOST}:aud")
        if aud is None:
            problems.append(f"{where}: no StringEquals condition on aud")
        elif _values(aud) != [AUDIENCE["aws"]]:
            problems.append(f"{where}: aud must be {AUDIENCE['aws']} (what configure-aws-credentials requests), "
                            f"not {aud!r}")
        subs = _sub_patterns(st)
        if not subs:
            problems.append(f"{where}: no condition on sub, so any repository on GitHub can assume this role")
        for op, pattern in subs:
            if op == "StringEquals" and ("*" in pattern or "?" in pattern):
                problems.append(f"{where}: StringEquals compares literally, so {pattern!r} matches no real token; "
                                f"use an exact sub")
            else:
                problems += _sub_problems(pattern, where)
    return problems


# ---------------------------------------------------------------------------
# Azure
# ---------------------------------------------------------------------------
def azure_allows(credential: dict, claims: dict) -> bool:
    claims = token(claims, "azure")
    return (credential.get("issuer") == claims.get("iss")
            and credential.get("subject") == claims.get("sub")
            and claims.get("aud") in credential.get("audiences", []))


def azure_lint(credential: dict) -> list[str]:
    problems = []
    if credential.get("issuer") != ISSUER:
        problems.append(f"issuer must be {ISSUER}, not {credential.get('issuer')!r}")
    if credential.get("audiences") != [AUDIENCE["azure"]]:
        problems.append(f"audiences must be [{AUDIENCE['azure']}] (what azure/login requests), "
                        f"not {credential.get('audiences')!r}")
    subject = credential.get("subject", "")
    if "*" in subject or "?" in subject:
        problems.append(f"subject {subject!r}: Azure compares the subject exactly, so a wildcard matches no token")
    elif ":ref:" in subject:
        problems.append(f"subject {subject!r} names a branch; a job that names an environment gets an "
                        f"environment subject instead, and a branch subject skips the environment's protection")
    else:
        problems += _sub_problems(subject, "subject")
    return problems


# ---------------------------------------------------------------------------
# GCP: a small CEL subset for attributeCondition
# ---------------------------------------------------------------------------
TOKEN_RE = re.compile(r"\s*(?:(==|!=|&&|\|\||!|\(|\)|,)|('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
                      r"|([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*))")


def _tokens(text: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            raise PolicyError(f"cannot parse attributeCondition near {text[pos:]!r}")
        op, string, name = m.groups()
        if op:
            out.append(("op", op))
        elif string:
            out.append(("str", string[1:-1].encode().decode("unicode_escape")))
        else:
            out.append(("name", name))
        pos = m.end()
    return out


class _Error:
    """A CEL evaluation error, such as reading a claim the token does not have."""

    def __repr__(self):
        return "<error>"


ERROR = _Error()


def _or(a, b):
    """CEL's || absorbs an error when the other side is true; otherwise the error stays."""
    if a is True or b is True:
        return True
    return ERROR if ERROR in (a, b) else False


def _and(a, b):
    """CEL's && absorbs an error when the other side is false."""
    if a is False or b is False:
        return False
    return ERROR if ERROR in (a, b) else True


class _Cel:
    """or := and ('||' and)* ; and := unary ('&&' unary)* ; unary := '!' unary | cmp ;
    cmp := term (('=='|'!=') term)? ; term := '(' or ')' | string | true | false | name | name.startsWith(string)."""

    def __init__(self, text: str, assertion: dict):
        self.toks = _tokens(text)
        self.i = 0
        self.assertion = assertion

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, kind=None, value=None):
        tok = self.peek()
        if tok[0] is None or (kind and tok[0] != kind) or (value and tok[1] != value):
            raise PolicyError(f"attributeCondition: expected {value or kind}, got {tok[1]!r}")
        self.i += 1
        return tok

    def parse(self):
        result = self.or_()
        if self.peek()[0] is not None:
            raise PolicyError(f"attributeCondition: unexpected {self.peek()[1]!r}")
        if result is not ERROR and not isinstance(result, bool):
            raise PolicyError("attributeCondition must be a boolean expression")
        return result

    def or_(self):
        left = self.and_()
        while self.peek() == ("op", "||"):
            self.take()
            left = _or(self._bool(left), self._bool(self.and_()))
        return left

    def and_(self):
        left = self.unary()
        while self.peek() == ("op", "&&"):
            self.take()
            left = _and(self._bool(left), self._bool(self.unary()))
        return left

    @staticmethod
    def _bool(v):
        if v is not ERROR and not isinstance(v, bool):
            raise PolicyError("attributeCondition: && and || need boolean operands")
        return v

    def unary(self):
        if self.peek() == ("op", "!"):
            self.take()
            v = self._bool(self.unary())
            return ERROR if v is ERROR else not v
        return self.cmp()

    def cmp(self):
        left = self.term()
        if self.peek() in (("op", "=="), ("op", "!=")):
            op = self.take()[1]
            right = self.term()
            if ERROR in (left, right):
                return ERROR
            return (left == right) if op == "==" else (left != right)
        return left

    def value(self, name: str):
        root, _, key = name.partition(".")
        if root != "assertion" or not key or "." in key:
            raise PolicyError(f"attributeCondition: only assertion.<claim> is modelled, not {name}")
        return self.assertion[key] if key in self.assertion else ERROR

    def term(self):
        kind, val = self.peek()
        if (kind, val) == ("op", "("):
            self.take()
            inner = self.or_()
            self.take("op", ")")
            return inner
        if kind == "str":
            self.take()
            return val
        if kind == "name":
            self.take()
            if val.endswith(".startsWith"):
                self.take("op", "(")
                prefix = self.take("str")[1]
                self.take("op", ")")
                v = self.value(val[: -len(".startsWith")])
                return ERROR if v is ERROR else str(v).startswith(prefix)
            if val in ("true", "false"):
                return val == "true"
            return self.value(val)
        raise PolicyError(f"attributeCondition: unexpected {val!r}")


def cel(expression: str, assertion: dict) -> bool:
    """Evaluate the CEL subset. A missing claim is an error; || and && absorb it as CEL does,
    and a condition that still ends in an error rejects the token."""
    return _Cel(expression, assertion).parse() is True


class _AnyClaims(dict):
    """Every claim present, as an empty string: enough to check that a condition parses."""

    def __contains__(self, key):
        return True

    def __missing__(self, key):
        return ""


def cel_check(expression: str) -> None:
    """Raise PolicyError if the condition is outside the modelled subset or not boolean."""
    _Cel(expression, _AnyClaims()).parse()


def cel_pins(expression: str, *claims: str) -> bool:
    """Whether the condition refuses a token whose ``claims`` have values that the condition does not name.

    It tries every combination of the strings in the condition (and "claim missing") for the other claims
    it reads, so ``a || b`` or ``!=`` is judged by what it admits, not by how it is written.
    """
    toks = _tokens(expression)
    literals = sorted({v for kind, v in toks if kind == "str"}) + [None]
    names = {v.split(".")[1] for kind, v in toks if kind == "name" and v.startswith("assertion.")}
    others = sorted(names - set(claims))
    strangers = [{c: value + "\0another" for c in claims} for value in ["", *literals[:-1]]] + [{}]
    if len(literals) ** len(others) > 20_000:
        raise PolicyError("attributeCondition reads too many claims to check every combination")
    for values in itertools.product(literals, repeat=len(others)):
        assertion = {k: v for k, v in zip(others, values) if v is not None}
        if any(cel(expression, {**assertion, **stranger}) for stranger in strangers):
            return False
    return True


def gcp_attributes(provider: dict, claims: dict) -> dict:
    attrs = {}
    for target, source in (provider.get("attributeMapping") or {}).items():
        if not re.fullmatch(r"assertion\.[A-Za-z_][A-Za-z0-9_]*", source):
            raise PolicyError(f"attributeMapping {target}: only assertion.<claim> is modelled, not {source!r}")
        key = source.split(".", 1)[1]
        if key in claims:
            attrs[target] = claims[key]
    if "google.subject" not in attrs:
        raise PolicyError("attributeMapping must map google.subject")
    return attrs


def _pool(provider: dict) -> str:
    return provider["name"].split("/providers/")[0]


def gcp_allows(provider: dict, binding: dict, claims: dict) -> bool:
    claims = token(claims, "gcp", provider)
    if (provider.get("oidc") or {}).get("issuerUri") != claims.get("iss"):
        return False
    audiences = (provider.get("oidc") or {}).get("allowedAudiences") or [GCP_AUDIENCE_PREFIX + provider["name"]]
    if claims.get("aud") not in audiences:
        return False
    condition = provider.get("attributeCondition")
    if condition and not cel(condition, claims):
        return False
    attrs = gcp_attributes(provider, claims)
    base = f"//iam.googleapis.com/{_pool(provider)}"
    identities = {f"principal:{base}/subject/{attrs['google.subject']}", f"principalSet:{base}/*"}
    identities |= {f"principalSet:{base}/{name}/{value}" for name, value in attrs.items() if name.startswith("attribute.")}
    for b in binding.get("bindings", []):
        if b.get("role") == WORKLOAD_IDENTITY_USER and identities & set(b.get("members", [])):
            return True
    return False


def gcp_lint(provider: dict, binding: dict) -> list[str]:
    problems = []
    if (provider.get("oidc") or {}).get("issuerUri") != ISSUER:
        problems.append(f"provider issuerUri must be {ISSUER}")
    condition = provider.get("attributeCondition")
    if not condition:
        problems.append("provider has no attributeCondition, so the pool accepts a token from any GitHub repository")
    else:
        cel_check(condition)
        if not cel_pins(condition, "repository", "repository_id"):
            problems.append("attributeCondition does not pin assertion.repository, so every repository "
                            "it admits (for example the whole organization) gets in")
        if not cel_pins(condition, "environment"):
            problems.append("attributeCondition does not pin assertion.environment, so pull request "
                            "and branch tokens are accepted too")
    base = f"principalSet://iam.googleapis.com/{_pool(provider)}"
    for b in binding.get("bindings", []):
        if b.get("role") != WORKLOAD_IDENTITY_USER:
            continue
        for member in b.get("members", []):
            if member == f"{base}/*":
                problems.append("binding grants every identity in the pool; another provider added to the "
                                "pool later would get this service account too")
            elif member.startswith("principalSet://") and "/attribute.repository/" not in member:
                problems.append(f"binding member {member} is not limited to one repository")
    return problems


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def decide(cloud: str, policy: dict, claims: dict, binding: dict | None = None) -> bool:
    if cloud == "aws":
        return aws_allows(policy, claims)
    if cloud == "azure":
        return azure_allows(policy, claims)
    return gcp_allows(policy, binding or {}, claims)


def lint(cloud: str, policy: dict, binding: dict | None = None) -> list[str]:
    if cloud == "aws":
        return aws_lint(policy)
    if cloud == "azure":
        return azure_lint(policy)
    return gcp_lint(policy, binding or {})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cloud", choices=["aws", "azure", "gcp"])
    ap.add_argument("policy", help="trust policy (aws), federated credential (azure) or pool provider (gcp)")
    ap.add_argument("claims", nargs="*", help="token claims as JSON files")
    ap.add_argument("--binding", help="gcp only: the service account's IAM policy")
    args = ap.parse_args(argv)
    if args.cloud == "gcp" and not args.binding:
        ap.error("gcp needs --binding")
    try:
        policy = load(args.policy)
        binding = load(args.binding) if args.binding else None
        problems = lint(args.cloud, policy, binding)
        rows = []
        for path in args.claims:
            claims = json.loads(Path(path).read_text(encoding="utf-8"))
            rows.append((decide(args.cloud, policy, claims, binding), Path(path).stem, claims.get("sub", "")))
    except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for p in problems:
        print(f"problem: {p}")
    for allowed, name, sub in rows:
        print(f"{'allow' if allowed else 'deny ':5}  {name:22} {sub}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
