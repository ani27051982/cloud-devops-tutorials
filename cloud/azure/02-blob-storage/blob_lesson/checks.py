"""Static checks for the storage account baseline and the lifecycle management policy.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

TIER_ORDER = ("tierToCool", "tierToCold", "tierToArchive", "delete")
# Early deletion: a blob moved out of (or deleted from) these tiers sooner is charged the rest.
MIN_DAYS = {"Cool": 30, "Cold": 90, "Archive": 180}
TIER_OF = {"tierToCool": "Cool", "tierToCold": "Cold", "tierToArchive": "Archive"}


def check_account(acc: dict) -> list[str]:
    p, b, out = acc["properties"], acc.get("blobServices", {}), []
    if p.get("minimumTlsVersion") != "TLS1_2":
        out.append("minimumTlsVersion must be TLS1_2")
    if not p.get("supportsHttpsTrafficOnly", False):
        out.append("supportsHttpsTrafficOnly must be true")
    if p.get("allowBlobPublicAccess", True):
        out.append("allowBlobPublicAccess must be false (no anonymous containers)")
    if p.get("allowSharedKeyAccess", True):
        out.append("allowSharedKeyAccess should be false: Entra ID and user delegation SAS only")
    if p.get("publicNetworkAccess") != "Disabled" and (acc.get("networkAcls") or {}).get("defaultAction") != "Deny":
        out.append("public network access (the default) without network rules that deny by default")
    if not b.get("isVersioningEnabled"):
        out.append("enable blob versioning (overwrites keep the previous version)")
    for key, days in (("deleteRetentionPolicy", 7), ("containerDeleteRetentionPolicy", 7)):
        pol = b.get(key, {})
        if not pol.get("enabled") or pol.get("days", 0) < days:
            out.append(f"{key} should be enabled for at least {days} days")
    if acc.get("sku", "").endswith("_LRS"):
        out.append("LRS keeps three copies in one datacenter; use ZRS (or GZRS) for exports")
    return out


def check_lifecycle(policy: dict, container: str = "orders") -> list[str]:
    out = []
    for rule in policy["rules"]:
        name, d = rule["name"], rule["definition"]
        prefixes = d.get("filters", {}).get("prefixMatch")
        if not prefixes:
            out.append(f"{name}: no prefixMatch, the rule applies to the whole account")
        for prefix in prefixes or []:
            if not prefix.startswith(container + "/"):
                out.append(f"{name}: prefixMatch {prefix} matches nothing in {container}: a prefix starts with the container")
        base = d["actions"].get("baseBlob", {})
        days = [(a, base[a]["daysAfterModificationGreaterThan"]) for a in TIER_ORDER if a in base]
        if [x for _, x in days] != sorted(x for _, x in days) or len({x for _, x in days}) != len(days):
            out.append(f"{name}: tiers must move later and colder: {days}")
        for (a, x), (b2, y) in zip(days, days[1:]):
            tier = TIER_OF.get(a)
            if tier and y - x < MIN_DAYS[tier]:
                out.append(f"{name}: {a} at {x} then {b2} at {y} leaves {tier} after {y - x} days "
                           f"(minimum {MIN_DAYS[tier]}: early deletion fee)")
        if base and "delete" not in base:
            out.append(f"{name}: no delete action, exports are kept forever")
        acts = d["actions"]
        if any(a.startswith("tierTo") for a in base) and "version" not in acts:
            out.append(f"{name}: old versions are never deleted")
    return out
