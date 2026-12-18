"""A least-privilege linter for IAM policy documents: the review rules, as code.

Author: Animesh Kumar Dubey

Each finding is ``(rule, sid, message)``. The rules are the ones a reviewer applies by
hand; AWS IAM Access Analyzer's policy validation covers more, but needs an account.

| Rule   | Finding                                                              |
|--------|----------------------------------------------------------------------|
| IAM001 | ``Allow`` with ``"Action": "*"`` or a whole service (``s3:*``)        |
| IAM002 | ``Allow`` on ``"Resource": "*"`` for actions that take a resource ARN  |
| IAM003 | ``Allow`` with ``NotAction`` or ``NotResource`` (allows the future)    |
| IAM004 | ``iam:PassRole`` without a role ARN and ``iam:PassedToService``         |
| IAM005 | a statement without a ``Sid``, or a duplicate ``Sid``                  |
| IAM006 | ``Version`` missing or not ``2012-10-17`` (policy variables break)     |
| IAM007 | a trust policy that any principal, or any GitHub repository, can use   |
"""

from __future__ import annotations

from .evaluator import VERSION, _as_list

# Actions that only work on "*" (no resource-level permissions); listing them on "*" is fine.
RESOURCE_STAR_OK = {
    "sts:getcalleridentity", "s3:listallmybuckets", "ec2:describe*", "logs:describe*",
    "ecr:getauthorizationtoken", "cloudwatch:putmetricdata", "xray:puttracesegments",
    "xray:puttelemetryrecords", "ssm:describeparameters",
}


def _star_ok(action: str) -> bool:
    a = action.lower()
    return a in RESOURCE_STAR_OK or any(p.endswith("*") and a.startswith(p[:-1]) for p in RESOURCE_STAR_OK)


def lint(document: dict, trust: bool = False) -> list[tuple[str, str, str]]:
    findings: list[tuple[str, str, str]] = []
    if document.get("Version") != VERSION:
        findings.append(("IAM006", "-", f"Version must be {VERSION}, policy variables are ignored otherwise"))
    statements = document.get("Statement", [])
    statements = [statements] if isinstance(statements, dict) else statements
    seen: set[str] = set()
    for i, st in enumerate(statements):
        sid = st.get("Sid") or f"#{i}"
        if "Sid" not in st:
            findings.append(("IAM005", sid, "statement has no Sid; reviews and diffs need names"))
        elif st["Sid"] in seen:
            findings.append(("IAM005", sid, "duplicate Sid"))
        seen.add(st.get("Sid", ""))
        if st.get("Effect") != "Allow":
            continue
        actions = [a for a in _as_list(st.get("Action")) if isinstance(a, str)]
        resources = _as_list(st.get("Resource"))
        if trust:
            findings += _lint_trust(sid, st)
            continue
        for a in actions:
            if a == "*" or a.endswith(":*"):
                findings.append(("IAM001", sid, f"action {a} grants a whole service"))
        if "NotAction" in st or "NotResource" in st:
            findings.append(("IAM003", sid, "Allow with NotAction/NotResource also allows every future action"))
        if "*" in resources:
            wide = [a for a in actions if not _star_ok(a)]
            if wide:
                findings.append(("IAM002", sid, f"Resource * for {', '.join(wide)}; name the ARNs"))
        if any(a.lower() in ("iam:passrole", "iam:*", "*") for a in actions):
            cond = st.get("Condition", {})
            passed_to = any("iam:passedtoservice" in {k.lower() for k in keys} for keys in cond.values())
            if "*" in resources or not passed_to:
                findings.append(("IAM004", sid, "iam:PassRole needs role ARNs and an iam:PassedToService condition"))
    return findings


def _lint_trust(sid: str, st: dict) -> list[tuple[str, str, str]]:
    out = []
    principal = st.get("Principal")
    cond = st.get("Condition", {})
    keys = {k.lower(): v for op in cond.values() for k, v in op.items()}
    if principal == "*" or (isinstance(principal, dict) and "*" in _as_list(principal.get("AWS"))):
        out.append(("IAM007", sid, "any AWS principal can assume this role"))
    fed = _as_list(principal.get("Federated")) if isinstance(principal, dict) else []
    if any("token.actions.githubusercontent.com" in f for f in fed):
        sub = _as_list(keys.get("token.actions.githubusercontent.com:sub"))
        aud = _as_list(keys.get("token.actions.githubusercontent.com:aud"))
        if not sub or any(s in ("*", "repo:*") or s.startswith("repo:*") for s in sub):
            out.append(("IAM007", sid, "GitHub OIDC trust without a repository-scoped sub condition"))
        if aud != ["sts.amazonaws.com"]:
            out.append(("IAM007", sid, "GitHub OIDC trust must pin aud to sts.amazonaws.com"))
    aws = _as_list(principal.get("AWS")) if isinstance(principal, dict) else []
    if any(a.endswith(":root") for a in aws) and "sts:externalid" not in keys:
        out.append(("IAM007", sid, "another account can assume this role without an sts:ExternalId"))
    return out
