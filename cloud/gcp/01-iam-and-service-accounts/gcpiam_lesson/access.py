"""Decide an access request the way Google Cloud IAM does: deny policies first, then allow.

Author: Animesh Kumar Dubey

A request is a principal, a permission and a resource. Allow policies are inherited:
the request names every attachment point it sits under (project, bucket, service
account), and a binding on any of them can grant the permission. Deny policies are
checked before any allow and win over it. Conditions are evaluated with cel.py;
a condition that cannot be evaluated never grants (and, in a deny rule, still denies).
Allow bindings may test names, types, times and tags; deny rules only the resource's tags,
which it inherits from everything it sits under.
"""

from __future__ import annotations

from datetime import datetime, timezone
from fnmatch import fnmatchcase

from .cel import CelError, evaluate, timestamp

# Predefined roles used by the lesson, with the permissions that matter here.
ROLES: dict[str, list[str]] = {
    "roles/owner": ["*"],
    "roles/editor": ["*"],  # minus IAM policy changes, see EDITOR_EXCLUDES
    "roles/viewer": ["*.get", "*.list"],
    "roles/storage.objectViewer": ["storage.objects.get", "storage.objects.list"],
    "roles/storage.objectCreator": ["storage.objects.create"],
    "roles/storage.objectAdmin": ["storage.objects.*"],
    "roles/storage.admin": ["storage.*"],
    "roles/pubsub.publisher": ["pubsub.topics.publish"],
    "roles/pubsub.subscriber": ["pubsub.subscriptions.consume", "pubsub.topics.attachSubscription"],
    "roles/datastore.user": ["datastore.entities.*", "datastore.databases.get"],
    "roles/run.invoker": ["run.routes.invoke"],
    "roles/logging.logWriter": ["logging.logEntries.create"],
    "roles/cloudtrace.agent": ["cloudtrace.traces.patch"],
    "roles/secretmanager.secretAccessor": ["secretmanager.versions.access"],
    "roles/iam.serviceAccountUser": ["iam.serviceAccounts.actAs"],
    "roles/iam.serviceAccountTokenCreator": ["iam.serviceAccounts.getAccessToken", "iam.serviceAccounts.getOpenIdToken",
                                             "iam.serviceAccounts.signBlob", "iam.serviceAccounts.signJwt"],
    "roles/iam.workloadIdentityUser": ["iam.serviceAccounts.getAccessToken", "iam.serviceAccounts.getOpenIdToken"],
}
EDITOR_EXCLUDES = ["*.setIamPolicy", "resourcemanager.projects.delete"]
BASIC_ROLES = {"roles/owner", "roles/editor", "roles/viewer"}


def grants(role: str, permission: str) -> bool:
    patterns = ROLES.get(role, [])
    if role == "roles/editor" and any(fnmatchcase(permission, p) for p in EDITOR_EXCLUDES):
        return False
    return any(fnmatchcase(permission, p) for p in patterns)


def v2_permission(permission: str) -> str:
    """storage.googleapis.com/objects.delete -> storage.objects.delete (deny policies use the former)."""
    if "/" not in permission:
        return permission
    service, rest = permission.split("/", 1)
    return f"{service.split('.')[0]}.{rest}"


def email(principal: str) -> str | None:
    for prefix in ("user:", "serviceAccount:"):
        if principal.startswith(prefix):
            return principal[len(prefix):]
    return None


def member_matches(member: str, principal: str, attributes: dict, groups: dict[str, list[str]]) -> bool:
    """Does an allow-policy member (or a deny-policy principal identifier) cover this principal?"""
    mail = email(principal)
    if member in ("allUsers", "principalSet://goog/public:all"):
        return True
    if member == "allAuthenticatedUsers":
        return principal != "anonymous"
    if member == principal:
        return True
    if member.startswith("group:") or member.startswith("principalSet://goog/group/"):
        group = member.split("group:", 1)[1] if member.startswith("group:") else member.rsplit("/", 1)[1]
        return principal in groups.get(group, [])
    if member.startswith("domain:"):
        return bool(mail) and mail.endswith("@" + member[len("domain:"):])
    if member.startswith("principal://goog/subject/"):
        return mail == member.rsplit("/", 1)[1]
    if member.startswith("principalSet://iam.googleapis.com/") and principal.startswith("principal://iam.googleapis.com/"):
        project, path = member.split("/workloadIdentityPools/", 1)
        pool, rest = path.split("/", 1)
        if not principal.startswith(f"{project.replace('principalSet:', 'principal:', 1)}/workloadIdentityPools/{pool}/"):
            return False  # another pool, or a pool of the same name in another project
        if rest == "*":
            return True
        if rest.startswith("attribute."):
            name, value = rest[len("attribute."):].split("/", 1)
            return attributes.get(name) == value
    return False


def condition_env(request: dict, tags: dict[str, str] | None = None) -> dict:
    when = timestamp(request["time"]) if request.get("time") else datetime.now(timezone.utc)
    r = request["resource"]
    return {"request": {"time": when},
            "resource": {"name": r["name"], "type": r.get("type", ""), "service": r.get("type", "").split("/")[0],
                         "tags": tags or {}}}


def condition_holds(condition: dict | None, request: dict, tags: dict[str, str] | None = None) -> bool | None:
    """True/False, or None when the expression cannot be evaluated."""
    if not condition:
        return True
    try:
        return evaluate(condition["expression"], condition_env(request, tags))
    except CelError:
        return None


def decide(policies: dict, request: dict) -> dict:
    """{"decision": ALLOW|DENY, "by": what decided it}."""
    principal, attrs = request["principal"], request.get("attributes", {})
    groups = policies.get("groups", {})
    perm = request["permission"]
    tags = {k: v for at in request["within"] for k, v in policies.get("tags", {}).get(at, {}).items()}

    for i, rule in enumerate(policies.get("deny", [])):
        if perm not in (v2_permission(p) for p in rule["deniedPermissions"]):
            continue
        if not any(member_matches(m, principal, attrs, groups) for m in rule["deniedPrincipals"]):
            continue
        if any(member_matches(m, principal, attrs, groups) for m in rule.get("exceptionPrincipals", [])):
            continue
        if condition_holds(rule.get("denialCondition"), request, tags) is False:
            continue  # unknown (None) still denies: deny rules fail closed
        return {"decision": "DENY", "by": f"deny rule {i + 1}: {rule['description']}"}

    for at in request["within"]:
        for b in policies["attachments"].get(at, {}).get("bindings", []):
            if not grants(b["role"], perm):
                continue
            if not any(member_matches(m, principal, attrs, groups) for m in b["members"]):
                continue
            if condition_holds(b.get("condition"), request, tags):
                return {"decision": "ALLOW", "by": f"{b['role']} on {at}"}
    return {"decision": "DENY", "by": "no binding grants it"}
