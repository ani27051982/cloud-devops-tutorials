"""Review rules for a bucket's lifecycle, encryption and policy, as code.

Author: Animesh Kumar Dubey

Each function returns a list of problems (empty = fine). The minimums are S3's own:
STANDARD_IA / ONEZONE_IA / GLACIER_IR bill at least 30 / 30 / 90 days of storage, so a
transition or expiration earlier than that pays for days you do not use. How young an
object may be when it moves to an IA class is not checked: S3 asked for 30 days until
July 2026 and accepts day 0 since.
"""

from __future__ import annotations

# storage class -> (order in the waterfall, minimum billed days)
CLASSES = {
    "STANDARD": (0, 0),
    "INTELLIGENT_TIERING": (1, 0),
    "STANDARD_IA": (2, 30),
    "ONEZONE_IA": (3, 30),
    "GLACIER_IR": (4, 90),
    "GLACIER": (5, 90),
    "DEEP_ARCHIVE": (6, 180),
}


def check_lifecycle(cfg: dict, versioned: bool = True) -> list[str]:
    problems: list[str] = []
    ids = [r.get("ID") for r in cfg.get("Rules", [])]
    if len(set(ids)) != len(ids) or None in ids:
        problems.append("every rule needs a unique ID")
    has_abort = False
    for rule in cfg.get("Rules", []):
        rid = rule.get("ID", "?")
        if rule.get("Status") != "Enabled":
            continue
        has_abort |= "AbortIncompleteMultipartUpload" in rule
        problems += _check_transitions(rid, rule.get("Transitions", []), "Days")
        problems += _check_transitions(rid, rule.get("NoncurrentVersionTransitions", []), "NoncurrentDays")
        exp = rule.get("Expiration", {}).get("Days")
        last = (rule.get("Transitions") or [None])[-1]
        if exp is not None and last:
            billed_until = last["Days"] + CLASSES[last["StorageClass"]][1]
            if exp < billed_until:
                problems.append(f"{rid}: expires at {exp} d but {last['StorageClass']} bills until {billed_until} d")
        if versioned and "Transitions" in rule and "NoncurrentVersionExpiration" not in rule:
            problems.append(f"{rid}: versioned bucket without NoncurrentVersionExpiration keeps every version forever")
        keep = rule.get("NoncurrentVersionExpiration", {}).get("NewerNoncurrentVersions")
        if versioned and exp is not None and keep:
            problems.append(f"{rid}: NewerNoncurrentVersions {keep} keeps the last versions of every expired object forever")
    if not has_abort:
        problems.append("no AbortIncompleteMultipartUpload: abandoned multipart parts are billed forever")
    return problems


def _check_transitions(rid: str, transitions: list[dict], days_key: str) -> list[str]:
    out, prev_days, prev_rank, prev_cls = [], -1, 0, "STANDARD"
    for t in transitions:
        cls, days = t["StorageClass"], t[days_key]
        rank, _ = CLASSES[cls]
        if days <= prev_days or rank <= prev_rank:
            out.append(f"{rid}: transitions must go down the waterfall with increasing days ({cls} at {days})")
        min_stay = CLASSES[prev_cls][1]
        if prev_days >= 0 and days - prev_days < min_stay:
            out.append(f"{rid}: leaves {prev_cls} after {days - prev_days} d, billed for {min_stay} d")
        prev_days, prev_rank, prev_cls = days, rank, cls
    return out


def check_encryption(cfg: dict) -> list[str]:
    rule = cfg["Rules"][0]
    default = rule["ApplyServerSideEncryptionByDefault"]
    out = []
    if default["SSEAlgorithm"] not in ("aws:kms", "aws:kms:dsse"):
        out.append("default encryption should be SSE-KMS (key policy and CloudTrail per decrypt)")
    if default["SSEAlgorithm"].startswith("aws:kms") and not rule.get("BucketKeyEnabled"):
        out.append("SSE-KMS without a bucket key calls KMS for every object (cost and throttling)")
    return out


def check_bucket_policy(policy: dict) -> list[str]:
    sids = {s.get("Sid") for s in policy["Statement"]}
    out = []
    tls = [s for s in policy["Statement"] if s["Effect"] == "Deny"
           and s.get("Condition", {}).get("Bool", {}).get("aws:SecureTransport") == "false"]
    if not tls:
        out.append("no Deny for aws:SecureTransport false: plain http is allowed")
    for s in policy["Statement"]:
        if s["Effect"] == "Allow" and s.get("Principal") in ("*", {"AWS": "*"}) and "Condition" not in s:
            out.append(f"{s.get('Sid')}: allows everyone")
    if None in sids:
        out.append("every statement needs a Sid")
    return out
