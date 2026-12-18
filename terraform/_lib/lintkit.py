"""Helpers for lesson 07: run tflint, Checkov and conftest and return their findings as plain data.

Author: Animesh Kumar Dubey

* tflint runs from PATH (pinned release in CI). ``aws=False`` strips the ``plugin "aws"`` block
  from ``.tflint.hcl`` so the bundled terraform ruleset runs offline.
* Checkov and conftest run from their pinned images (``tfkit.CHECKOV_IMAGE``, ``tfkit.CONFTEST_IMAGE``)
  with the lesson folder mounted read-only.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from testkit import need, sh

import tfkit


def tflint(target: Path, tmp: Path, aws: bool, plugin_dir: Path | None = None) -> list[tuple[str, str, int]]:
    """Sorted (rule, file name, line) for every issue tflint reports in ``target``."""
    need("tflint")
    config = target.parent / ".tflint.hcl"
    if not aws:
        text = re.sub(r'plugin "aws" \{.*?\n\}\n', "", config.read_text(), flags=re.S)
        config = tmp / "tflint-offline.hcl"
        config.write_text(text)
    env = {"TFLINT_PLUGIN_DIR": str(plugin_dir)} if plugin_dir else {}
    p = sh(["tflint", f"--chdir={target}", f"--config={config}", "--format=json"], check=False, timeout=300, env=env)
    report = json.loads(p.stdout)
    assert not report.get("errors"), report["errors"]
    return sorted((i["rule"]["name"], Path(i["range"]["filename"]).name, i["range"]["start"]["line"])
                  for i in report["issues"])


def _checkov_json(stdout: str) -> dict:
    data = json.loads(stdout)
    results = data[0] if isinstance(data, list) else data
    r = results.get("results", {})
    return {"passed": {(c["check_id"], c["resource"]) for c in r.get("passed_checks", [])},
            "failed": {(c["check_id"], c["resource"]) for c in r.get("failed_checks", [])}}


def checkov_dir(lesson: Path, sub: str) -> dict:
    """Checkov on the .tf files of ``lesson/sub`` with the lesson's ``.checkov.yaml``."""
    p = tfkit.docker_tool(tfkit.CHECKOV_IMAGE, lesson, ["--config-file", ".checkov.yaml", "-d", sub,
                                                        "--framework", "terraform", "-o", "json"])
    assert p.returncode in (0, 1), p.stdout + p.stderr
    return _checkov_json(p.stdout)


def checkov_plan(lesson: Path, workdir: Path, plan_json: str) -> dict:
    """Checkov on a plan JSON file in ``workdir`` with the lesson's check list."""
    (workdir / ".checkov.yaml").write_text((lesson / ".checkov.yaml").read_text())
    p = tfkit.docker_tool(tfkit.CHECKOV_IMAGE, workdir, ["--config-file", ".checkov.yaml", "-f", plan_json,
                                                         "--framework", "terraform_plan", "-o", "json"])
    assert p.returncode in (0, 1), p.stdout + p.stderr
    return _checkov_json(p.stdout)


def conftest(mount: Path, args: list[str]) -> subprocess.CompletedProcess:
    return tfkit.docker_tool(tfkit.CONFTEST_IMAGE, mount, [*args, "--no-color"] if args[0] == "verify" else args)


def conftest_failures(mount: Path, policy: str, files: list[str]) -> dict[str, list[str]]:
    """{file: sorted deny messages} for ``conftest test`` of plan JSON files."""
    p = conftest(mount, ["test", "--no-color", "--policy", policy, "-o", "json", *files])
    assert p.returncode in (0, 1), p.stdout + p.stderr
    return {r["filename"]: sorted(f["msg"] for f in r.get("failures") or []) for r in json.loads(p.stdout)}
