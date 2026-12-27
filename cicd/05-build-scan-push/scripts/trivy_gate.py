#!/usr/bin/env python3
"""Severity gate on a Trivy JSON report: fail the build on blocking findings, print a summary table.

Author: Animesh Kumar Dubey

Called by workflows/build-scan-push.yml after `trivy image --format json`.

A finding blocks when its severity is in --fail-on (default CRITICAL), it has a
fixed version (with --ignore-unfixed: nobody can fix what has no fix yet, so it
should not stop a release), and no unexpired allowlist entry accepts it. The same
vulnerability in the same package version, found in several files of the image,
counts once.

Exit codes: 0 pass, 1 blocking findings, 2 unreadable report or allowlist.

    trivy_gate.py trivy.json --fail-on CRITICAL --ignore-unfixed --allowlist allowlist.yaml
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import yaml

SEVERITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]


class GateError(ValueError):
    """The report or the allowlist cannot be used."""


def findings(report: dict) -> list[dict]:
    if not isinstance(report, dict) or report.get("SchemaVersion") != 2 or not isinstance(report.get("Results"), list):
        raise GateError("not a Trivy JSON report (SchemaVersion 2 with a Results list)")
    seen: dict[tuple, dict] = {}
    for result in report["Results"]:
        for v in result.get("Vulnerabilities") or []:
            key = (v["VulnerabilityID"], v["PkgName"], v.get("InstalledVersion", ""))
            if key in seen:
                seen[key]["targets"].append(result.get("Target", ""))
                continue
            severity = v.get("Severity", "UNKNOWN").upper()
            seen[key] = {"id": v["VulnerabilityID"], "package": v["PkgName"], "installed": v.get("InstalledVersion", ""),
                         "fixed": v.get("FixedVersion", ""), "severity": severity if severity in SEVERITIES else "UNKNOWN",
                         "targets": [result.get("Target", "")]}
    return list(seen.values())


def load_allowlist(data: dict | None) -> list[dict]:
    entries = data.get("accepted") if isinstance(data, dict) else data
    if not isinstance(data or {}, dict) or not isinstance(entries or [], list):
        raise GateError("allowlist: accepted must be a list of entries")
    entries = entries or []
    for i, e in enumerate(entries, start=1):
        if not isinstance(e, dict):
            raise GateError(f"allowlist entry {i} is not a mapping")
        missing = [k for k in ("id", "reason", "expires") if not e.get(k)]
        if missing:
            raise GateError(f"allowlist entry {i} has no {', '.join(missing)}")
        if isinstance(e["expires"], dt.datetime):          # YAML reads a date with a time as a datetime
            e["expires"] = e["expires"].date()
        if not isinstance(e["expires"], dt.date):
            try:
                e["expires"] = dt.date.fromisoformat(str(e["expires"]))
            except ValueError as err:
                raise GateError(f"allowlist entry {i} expires is not a YYYY-MM-DD date") from err
    return entries


def decide(report: dict, fail_on: list[str], ignore_unfixed: bool = True, allowlist: list[dict] | None = None,
           today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    all_findings = findings(report)
    counts = {s: sum(f["severity"] == s for f in all_findings) for s in SEVERITIES}
    blocking, accepted, expired, unfixed = [], [], [], []
    for f in sorted(all_findings, key=lambda f: (SEVERITIES.index(f["severity"]), f["id"], f["package"])):
        if f["severity"] not in fail_on:
            continue
        if ignore_unfixed and not f["fixed"]:
            unfixed.append(f["id"])
            continue
        entries = [e for e in allowlist or [] if e["id"] == f["id"] and e.get("package", f["package"]) == f["package"]]
        entry = max(entries, key=lambda e: e["expires"], default=None)      # a renewed entry counts, not the old one
        if entry and entry["expires"] >= today:
            accepted.append({"id": f["id"], "reason": entry["reason"], "expires": entry["expires"].isoformat()})
            continue
        if entry:
            expired.append({"id": f["id"], "expired": entry["expires"].isoformat()})
        blocking.append({k: f[k] for k in ("id", "severity", "package", "installed", "fixed")})
    return {"counts": counts, "blocking": blocking, "accepted": accepted, "expired_allowlist": expired,
            "ignored_unfixed": unfixed, "passed": not blocking}


def render(decision: dict, fail_on: list[str], artifact: str) -> str:
    lines = [f"### Trivy: {artifact}", "", "| " + " | ".join(SEVERITIES) + " |", "|" + "---|" * len(SEVERITIES),
             "| " + " | ".join(str(decision["counts"][s]) for s in SEVERITIES) + " |", ""]
    for b in decision["blocking"]:
        lines.append(f"- blocking: {b['id']} {b['severity']} {b['package']} {b['installed']} -> {b['fixed']}")
    for a in decision["accepted"]:
        lines.append(f"- accepted until {a['expires']}: {a['id']} ({a['reason']})")
    for e in decision["expired_allowlist"]:
        lines.append(f"- allowlist entry for {e['id']} expired on {e['expired']}")
    if decision["ignored_unfixed"]:
        lines.append(f"- ignored, no fix released yet: {', '.join(decision['ignored_unfixed'])}")
    verdict = "PASS" if decision["passed"] else "FAIL"
    lines.append(f"gate: {verdict} ({len(decision['blocking'])} blocking {'/'.join(fail_on)})")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="severity gate on a Trivy JSON report")
    parser.add_argument("report", type=Path)
    parser.add_argument("--fail-on", default="CRITICAL", help="comma-separated severities that block")
    parser.add_argument("--ignore-unfixed", action="store_true", help="findings without a fixed version never block")
    parser.add_argument("--allowlist", type=Path)
    parser.add_argument("--summary", type=Path, help="append the table here (for $GITHUB_STEP_SUMMARY)")
    parser.add_argument("--today", type=dt.date.fromisoformat, help="date for allowlist expiry (tests)")
    args = parser.parse_args(argv)
    fail_on = [s.strip().upper() for s in args.fail_on.split(",") if s.strip()]
    if not fail_on:
        print("trivy gate: --fail-on names no severity, so nothing could ever block", file=sys.stderr)
        return 2
    unknown = set(fail_on) - set(SEVERITIES)
    if unknown:
        print(f"trivy gate: unknown severity {sorted(unknown)}", file=sys.stderr)
        return 2
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        allowlist = load_allowlist(yaml.safe_load(args.allowlist.read_text(encoding="utf-8"))) if args.allowlist else []
        decision = decide(report, fail_on, args.ignore_unfixed, allowlist, args.today)
    except yaml.YAMLError as err:
        print(f"trivy gate: the allowlist is not valid YAML: {err}", file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError, GateError, KeyError) as err:
        print(f"trivy gate: {err}", file=sys.stderr)
        return 2
    text = render(decision, fail_on, report.get("ArtifactName", args.report.name))
    print(text, end="")
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as out:
            out.write(text)
    return 0 if decision["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
