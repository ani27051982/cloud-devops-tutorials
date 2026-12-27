"""Check Azure role assignments for a workload identity against what it needs.

Author: Animesh Kumar Dubey

Input: the identity, what it needs (a data action on a resource), and its role
assignments in the shape ``az role assignment list`` prints. Output: problems as
sentences. The rules:

* RA001 every need is granted by a role at that scope or above (``Reader`` and
  ``Contributor`` are control-plane roles and grant no blob data access);
* RA002 no privileged control-plane role (Owner, Contributor, User Access Administrator,
  Role Based Access Control Administrator) for an application identity;
* RA003 data roles scoped to the resource, not to a subscription or resource group;
* RA004 a role that grants more data actions than the needs (a reader with Contributor);
* RA005 an ABAC condition needs conditionVersion 2.0;
* RA006 principalType set (it skips a directory lookup that fails for a new identity);
* RA007 unknown role ids are flagged for review; RA008 duplicates.
"""

from __future__ import annotations

# A subset of Azure's built-in roles: id -> (name, data actions granted, privileged)
BUILTIN = {
    "8e3af657-a8ff-443c-a75c-2fe8c4bcb635": ("Owner", set(), True),
    "b24988ac-6180-42a0-ab88-20f7382dd24c": ("Contributor", set(), True),
    "acdd72a7-3385-48ef-bd42-f606fba81ae7": ("Reader", set(), False),
    "18d7d88d-d35e-4fb5-a5c3-7773c20a72d9": ("User Access Administrator", set(), True),
    "f58310d9-a9f6-439a-9e8d-f62e7b41a168": ("Role Based Access Control Administrator", set(), True),
    "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1": ("Storage Blob Data Reader", {"blob:read"}, False),
    "ba92f5b4-2d11-453d-a403-e96b0029c9fe": ("Storage Blob Data Contributor", {"blob:read", "blob:write", "blob:delete"}, False),
    "b7e6dc6d-f1e8-4753-8033-0f276bb0955b": ("Storage Blob Data Owner", {"blob:read", "blob:write", "blob:delete", "blob:acl"}, False),
    "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39": ("Azure Service Bus Data Sender", {"servicebus:send"}, False),
    "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0": ("Azure Service Bus Data Receiver", {"servicebus:receive"}, False),
    "4633458b-17de-408a-b874-0445c86b69e6": ("Key Vault Secrets User", {"secrets:get"}, False),
    "7f951dda-4ed3-4680-a7ca-43fe172d538d": ("AcrPull", {"acr:pull"}, False),
}
APP_PRINCIPALS = {"ServicePrincipal", "ManagedIdentity"}


def role_id(assignment: dict) -> str:
    return assignment["roleDefinitionId"].rstrip("/").rsplit("/", 1)[-1].lower()


def role_name(assignment: dict) -> str:
    return BUILTIN.get(role_id(assignment), (f"role {role_id(assignment)}",))[0]


def covers(scope: str, resource: str) -> bool:
    s, r = scope.rstrip("/").lower(), resource.rstrip("/").lower()
    return r == s or r.startswith(s + "/")


def short(resource: str) -> str:
    """``.../storageAccounts/st1/blobServices/default/containers/exports`` -> ``st1/exports``."""
    parts = [p for p in resource.split("/") if p]
    if "providers" not in parts:
        return resource
    i = parts.index("providers")
    name = parts[i + 3] if len(parts) > i + 3 else parts[-1]
    return name if parts[-1] == name else f"{name}/{parts[-1]}"


def granted(assignment: dict) -> set[str]:
    """Data actions the assignment grants; an ABAC condition that excludes deletes removes them."""
    data = set(BUILTIN.get(role_id(assignment), ("", set(), False))[1])
    cond = assignment.get("condition") or ""
    if "!(ActionMatches{" in cond and "blobs/delete" in cond:
        data.discard("blob:delete")
    return data


def scope_level(scope: str) -> str:
    parts = [p for p in scope.lower().split("/") if p]
    if "managementgroups" in parts:  # /providers/Microsoft.Management/managementGroups/<name>
        return "management group"
    if len(parts) <= 2:
        return "subscription" if parts[:1] == ["subscriptions"] else "management group"
    if len(parts) <= 4 and parts[2] == "resourcegroups":
        return "resource group"
    return "resource"


def check(doc: dict) -> list[str]:
    who, needs, assignments = doc["identity"], doc["needs"], doc["assignments"]
    out: list[str] = []
    for need in needs:
        if not any(need["action"] in granted(a) and covers(a["scope"], need["resource"]) for a in assignments):
            out.append(f"RA001 {who} needs {need['action']} on {short(need['resource'])}: no assignment grants it")
    needed = {n["action"] for n in needs}
    seen = set()
    for a in assignments:
        rid, name = role_id(a), role_name(a)
        key = (rid, a["scope"].lower(), a.get("principalId"))
        if key in seen:
            out.append(f"RA008 {name} at {a['scope']} is assigned twice")
        seen.add(key)
        if rid not in BUILTIN:
            out.append(f"RA007 {name} is not a known built-in role: review its actions")
            continue
        _, _, privileged = BUILTIN[rid]
        data = granted(a)
        if privileged and a.get("principalType", "ServicePrincipal") in APP_PRINCIPALS:
            out.append(f"RA002 {name} for an application identity at {scope_level(a['scope'])} scope")
        if data and scope_level(a["scope"]) != "resource":
            out.append(f"RA003 {name} at {scope_level(a['scope'])} scope: scope data roles to the resource ({short(a['scope'])})")
        if data and needed and not data & needed:
            out.append(f"RA004 {name} grants {', '.join(sorted(data))}, which nothing needs")
        elif data and needed and data - needed and data & needed:
            out.append(f"RA004 {name} also grants {', '.join(sorted(data - needed))}, which nothing needs")
        if a.get("condition") and a.get("conditionVersion") != "2.0":
            out.append(f"RA005 {name}: a condition needs conditionVersion 2.0")
        if not a.get("principalType"):
            out.append(f"RA006 {name}: set principalType (ServicePrincipal for a managed identity)")
    return out
