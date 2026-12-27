"""Static checks for a bucket definition against the export bucket's baseline.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

ORDER = ["STANDARD", "NEARLINE", "COLDLINE", "ARCHIVE"]
MIN_DAYS = {"STANDARD": 0, "NEARLINE": 30, "COLDLINE": 90, "ARCHIVE": 365}  # minimum storage duration


def check_bucket(b: dict) -> list[str]:
    out = []
    iam = b.get("iamConfiguration", {})
    if not iam.get("uniformBucketLevelAccess", {}).get("enabled"):
        out.append("GS001 uniform bucket-level access off: object ACLs can grant access IAM does not show")
    if iam.get("publicAccessPrevention") != "enforced":
        out.append("GS002 public access prevention not enforced")
    if not b.get("versioning", {}).get("enabled"):
        out.append("GS003 versioning off: an overwrite or delete cannot be undone")
    if int(b.get("softDeletePolicy", {}).get("retentionDurationSeconds", 0)) < 7 * 86400:
        out.append("GS004 soft delete shorter than 7 days")
    if b.get("storageClass") != "STANDARD":
        out.append(f"GS005 default class {b.get('storageClass')}: new exports are read the next day; start in STANDARD")

    rules = b.get("lifecycle", {}).get("rule", [])
    moves = sorted(((r["condition"]["age"], r["action"]["storageClass"]) for r in rules
                    if r["action"]["type"] == "SetStorageClass"), key=lambda m: m[0])
    last_class = "STANDARD"
    for age, cls in moves:
        if ORDER.index(cls) <= ORDER.index(last_class):
            out.append(f"GS006 move to {cls} at {age} days is not to a colder class than {last_class}")
        last_class = cls
    for r in rules:
        if r["action"]["type"] == "SetStorageClass" and not r["condition"].get("matchesStorageClass"):
            out.append(f"GS007 move to {r['action']['storageClass']} without matchesStorageClass: say which class it moves from")
    deletes = [r for r in rules if r["action"]["type"] == "Delete" and r["condition"].get("isLive", True) is not False]
    for r in deletes:  # a lifecycle move keeps the object's age: the minimum is not counted again from the move
        age = r["condition"]["age"]
        reached = next((cls for since, cls in reversed(moves) if since < age), "STANDARD")
        if age < MIN_DAYS[reached]:
            out.append(f"GS008 delete at {age} days is inside {reached}'s {MIN_DAYS[reached]}-day minimum: early deletion is charged")
    noncurrent = [r for r in rules if r["action"]["type"] == "Delete" and r["condition"].get("isLive") is False]
    if b.get("versioning", {}).get("enabled") and not noncurrent:
        out.append("GS009 versioning without a noncurrent-version rule: old versions are kept and billed forever")
    if not any(r["action"]["type"] == "AbortIncompleteMultipartUpload" for r in rules):
        out.append("GS010 no AbortIncompleteMultipartUpload rule: abandoned XML multipart uploads are billed")
    return out
