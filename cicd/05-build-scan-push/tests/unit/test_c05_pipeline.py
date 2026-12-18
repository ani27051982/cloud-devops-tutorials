"""Unit tests for the build-scan-push lesson: the workflow's shape and the Trivy gate's decisions on fixture reports.

Author: Animesh Kumar Dubey

The gate is tested on fixture reports, never on today's CVE count of the real image,
which changes every week.
"""

import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

import cicdkit

LESSON = Path(__file__).resolve().parents[2]
WF = cicdkit.load_workflow(LESSON / "workflows" / "build-scan-push.yml")
gate = cicdkit.load_module(LESSON / "scripts" / "trivy_gate.py")
REPORTS = LESSON / "fixtures" / "reports"
ALLOW = LESSON / "fixtures" / "allowlists"
TODAY = dt.date(2026, 6, 1)


def report(name: str) -> dict:
    return json.loads((REPORTS / f"{name}.json").read_text())


def allowlist(name: str) -> list:
    return gate.load_allowlist(yaml.safe_load((ALLOW / f"{name}.yaml").read_text()))


def scripts(job: str) -> str:
    return "\n".join(s.get("run", "") for s in WF["jobs"][job]["steps"])


def test_actionlint_is_clean():
    out = cicdkit.actionlint_lesson(LESSON)
    assert out.returncode == 0, out.stdout + out.stderr


def test_repository_rules():
    assert cicdkit.rule_problems(WF, allowed_writes={"push": {"packages"}}) == []


def test_only_the_push_job_can_write_and_only_on_push():
    assert cicdkit.write_permissions(WF["jobs"]["build"].get("permissions")) == set()
    assert WF["jobs"]["push"]["needs"] == "build"
    assert WF["jobs"]["push"]["if"] == "github.event_name == 'push'"


def test_push_publishes_the_scanned_bytes():
    uses = cicdkit.uses_of(WF)
    assert "docker/build-push-action@v6" in uses and "docker/setup-buildx-action@v3" in uses
    push_uses = [s.get("uses", "") for s in WF["jobs"]["push"]["steps"]]
    assert not [u for u in push_uses if u.startswith("docker/build-push-action")], "no second build in the push job"
    assert 'docker load -i "$RUNNER_TEMP/image/orders.tar"' in scripts("push")
    assert 'docker save orders:ci -o "$RUNNER_TEMP/orders.tar"' in scripts("build")


def test_scanner_and_sbom_images_are_pinned():
    assert WF["env"]["TRIVY_IMAGE"] == "aquasec/trivy:0.77.0"
    assert WF["env"]["SYFT_IMAGE"] == "anchore/syft:v1.58.0"
    for image in (WF["env"]["TRIVY_IMAGE"], WF["env"]["SYFT_IMAGE"]):
        assert cicdkit.image_pinned(image)


def test_scan_and_gate_flags():
    build = scripts("build")
    for flag in ["--input /work/orders.tar", "--scanners vuln", "--ignore-unfixed", "--format json"]:
        assert flag in build
    assert "--fail-on CRITICAL --ignore-unfixed" in build
    assert "-o spdx-json=/work/sbom.spdx.json" in build


@pytest.mark.parametrize("name,allow,today,passed,blocking", [
    ("clean", None, TODAY, True, []),
    ("critical-fixed", None, TODAY, False, ["CVE-0000-1001"]),
    ("critical-unfixed", None, TODAY, True, []),
    ("high-only", None, TODAY, True, []),
    ("critical-in-two-binaries", None, TODAY, False, ["CVE-0000-4001"]),
    ("critical-fixed", "accepts-1001", TODAY, True, []),
    ("critical-fixed", "expired-1001", TODAY, False, ["CVE-0000-1001"]),
    ("critical-fixed", "accepts-1001", dt.date(2100, 1, 1), False, ["CVE-0000-1001"]),
])
def test_decisions(name, allow, today, passed, blocking):
    d = gate.decide(report(name), ["CRITICAL"], True, allowlist(allow) if allow else [], today)
    assert d["passed"] is passed
    assert [b["id"] for b in d["blocking"]] == blocking


def test_unfixed_blocks_without_the_flag():
    d = gate.decide(report("critical-unfixed"), ["CRITICAL"], ignore_unfixed=False, today=TODAY)
    assert [b["id"] for b in d["blocking"]] == ["CVE-0000-2001"]


def test_a_finding_in_two_files_counts_once():
    (f,) = gate.findings(report("critical-in-two-binaries"))
    assert f["targets"] == ["orders", "migrate"]


def test_wider_gate():
    d = gate.decide(report("high-only"), ["CRITICAL", "HIGH"], True, today=TODAY)
    assert [b["id"] for b in d["blocking"]] == ["CVE-0000-3001"]
    assert d["counts"] == {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 1, "LOW": 1, "UNKNOWN": 0}


@pytest.mark.parametrize("args,code,text", [
    (["clean.json"], 0, "gate: PASS (0 blocking CRITICAL)"),
    (["critical-fixed.json", "--ignore-unfixed"], 1, "blocking: CVE-0000-1001 CRITICAL stdlib v1.27.4 -> 1.27.5"),
    (["critical-unfixed.json", "--ignore-unfixed"], 0, "ignored, no fix released yet: CVE-0000-2001"),
    (["critical-fixed.json", "--allowlist", "ALLOW/accepts-1001.yaml"], 0, "accepted until 2099-12-31: CVE-0000-1001"),
    (["critical-fixed.json", "--allowlist", "ALLOW/expired-1001.yaml"], 1, "allowlist entry for CVE-0000-1001 expired on 2026-01-31"),
    (["critical-fixed.json", "--allowlist", "ALLOW/no-reason.yaml"], 2, "allowlist entry 1 has no reason"),
    (["not-a-report.json"], 2, "not a Trivy JSON report"),
    (["clean.json", "--fail-on", "SEVERE"], 2, "unknown severity ['SEVERE']"),
])
def test_cli(tmp_path, capsys, args, code, text):
    argv = [str(REPORTS / args[0])] + [a.replace("ALLOW", str(ALLOW)) for a in args[1:]] + ["--today", "2026-06-01"]
    summary = tmp_path / "summary.md"
    assert gate.main(argv + ["--summary", str(summary)]) == code
    out = capsys.readouterr()
    assert text in out.out + out.err
    if code != 2:
        assert summary.read_text().startswith("### Trivy: orders.tar")


def test_allowlist_in_the_repository_is_valid():
    assert gate.load_allowlist(yaml.safe_load((LESSON / "allowlist.yaml").read_text())) == []


def test_push_script_passes_shellcheck():
    out = cicdkit.shellcheck(LESSON / "scripts" / "push-tags.sh")
    assert out.returncode == 0, out.stdout
