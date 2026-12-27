"""Static checks for allow policies, service accounts and workload identity providers.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import re

from .access import ROLES
from .cel import CelError, evaluate, timestamp

IMPERSONATION = {"roles/iam.serviceAccountUser", "roles/iam.serviceAccountTokenCreator", "roles/iam.workloadIdentityUser"}
DEFAULT_SA = re.compile(r"(-compute@developer\.gserviceaccount\.com|@appspot\.gserviceaccount\.com)$")
CUSTOM_ROLE = re.compile(r"^(projects|organizations)/[^/]+/roles/[A-Za-z0-9_.]+$")
SAMPLE_ENV = {"request": {"time": timestamp("2026-01-01T00:00:00Z")},
              "resource": {"name": "projects/p/x", "type": "t/T", "service": "t", "tags": {}}}
TAG_FUNCTIONS = {"matchTag", "matchTagId", "hasTagKey", "hasTagKeyId"}


def check_policy(policies: dict) -> list[str]:
    out = []
    for at, pol in policies["attachments"].items():
        project_level = at.startswith("projects/") and at.count("/") == 1
        seen: set[str] = set()
        for b in pol["bindings"]:
            role, members, cond = b["role"], b["members"], b.get("condition")
            where = f"{at} {role}"
            if role in {"roles/owner", "roles/editor"}:
                out.append(f"GI001 {where}: basic role; grant the predefined roles the workload uses")
            for m in members:
                if m in ("allUsers", "allAuthenticatedUsers"):
                    out.append(f"GI002 {where}: {m} makes it public")
                if DEFAULT_SA.search(m):
                    out.append(f"GI006 {where}: default service account {m.split(':', 1)[1]}; use a dedicated one")
                if m.startswith("user:") and project_level:
                    out.append(f"GI007 {where}: {m} granted directly; grant a group")
                if m.startswith("principalSet://") and m.endswith("/*"):
                    out.append(f"GI008 {where}: the whole identity pool; bind attribute.repository/<owner>/<repo>")
            if role in IMPERSONATION and project_level:
                out.append(f"GI003 {where}: impersonation granted on every service account; grant it on one service account")
            if cond:
                if pol.get("version") != 3:
                    out.append(f"GI004 {at}: conditional binding needs policy version 3 (got {pol.get('version')})")
                if not cond.get("title"):
                    out.append(f"GI005 {where}: condition without a title")
                try:
                    evaluate(cond["expression"], SAMPLE_ENV)
                except CelError as e:
                    out.append(f"GI005 {where}: condition does not evaluate ({e})")
            if role not in ROLES and not CUSTOM_ROLE.match(role):
                out.append(f"GI009 {where}: unknown role")
            if not cond:
                if role in seen:
                    out.append(f"GI010 {where}: role bound twice; merge the members")
                seen.add(role)
    for rule in policies.get("deny", []):
        expression = rule.get("denialCondition", {}).get("expression", "")
        names = set(re.findall(r"[A-Za-z_]\w*", re.sub(r"\"[^\"]*\"|'[^']*'", "", expression)))
        if names - TAG_FUNCTIONS - {"resource"}:
            out.append(f"GI011 deny rule '{rule['description']}': a denialCondition may only test resource tags")
    return out


def check_service_accounts(accounts: list[dict]) -> list[str]:
    out = []
    for sa in accounts:
        user_keys = [k for k in sa["keys"] if k["keyType"] == "USER_MANAGED"]
        if user_keys:
            out.append(f"SA001 {sa['email']}: {len(user_keys)} user-managed key(s); attach the account or use workload identity")
        if DEFAULT_SA.search(sa["email"]):
            out.append(f"SA002 {sa['email']}: default service account in use by {sa['attachedTo']}")
    return out


def check_provider(provider: dict) -> list[str]:
    out = []
    mapping = provider.get("attributeMapping", {})
    cond = provider.get("attributeCondition", "")
    if provider.get("oidc", {}).get("issuerUri") != "https://token.actions.githubusercontent.com":
        out.append("WI001 issuer is not GitHub Actions")
    if not cond:
        out.append("WI002 no attributeCondition: any GitHub repository's token is accepted by the pool")
    elif not re.search(r"assertion\.(repository_owner_id|repository_id|repository_owner|repository)\b", cond):
        out.append("WI003 attributeCondition does not pin the repository or its owner")
    if "attribute.repository" not in mapping:
        out.append("WI004 no attribute.repository mapping: bindings cannot name one repository")
    if mapping.get("google.subject") != "assertion.sub":
        out.append("WI005 google.subject should map assertion.sub")
    return out
