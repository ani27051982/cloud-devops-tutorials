#!/usr/bin/env python3
"""Checks callers against the contract of a reusable workflow or a composite action.

Author: Animesh Kumar Dubey

A reusable workflow's contract is its on.workflow_call block (inputs with types and
required flags, secrets, outputs); a composite action's is its inputs and outputs.
GitHub checks some of this only when the caller runs; actionlint checks it for local
files. This script states each rule as a sentence, so a test can name the rule a
caller breaks, and it also works on a callee from another repository that
actionlint cannot read.

    contract.py <caller.yml> <callee workflow.yml>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml

EXPR = re.compile(r"^\s*\$\{\{.*\}\}\s*$", re.S)
PASTED_INPUT = re.compile(r"\$\{\{[^}]*\binputs\.")
PY_TYPES = {"string": (str,), "number": (int, float), "boolean": (bool,)}


def load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if True in data:            # YAML 1.1 reads the key "on" as True
        data["on"] = data.pop(True)
    return data


def workflow_contract(callee: dict) -> dict:
    on = callee.get("on") or {}
    call = on.get("workflow_call") if isinstance(on, dict) else None
    if call is None:
        raise ValueError("the callee has no on.workflow_call trigger, so it cannot be called")
    call = call or {}
    return {"inputs": call.get("inputs") or {}, "secrets": call.get("secrets") or {}, "outputs": call.get("outputs") or {}}


def _type_of(value: Any) -> str:
    return next((name for name, types in PY_TYPES.items() if isinstance(value, types) and not
                 (name == "number" and isinstance(value, bool))), type(value).__name__)


def check_inputs(given: dict, declared: dict, where: str) -> list[str]:
    problems = []
    for name, spec in declared.items():
        spec = spec or {}
        if spec.get("required") and "default" not in spec and name not in given:
            problems.append(f"{where}: required input {name} is not passed")
    for name, value in given.items():
        if name not in declared:
            problems.append(f"{where}: input {name} is not declared by the callee")
            continue
        want = (declared[name] or {}).get("type")
        if want and not (isinstance(value, str) and EXPR.match(value)):
            if want not in PY_TYPES or not isinstance(value, PY_TYPES[want]) or (want == "number" and isinstance(value, bool)):
                problems.append(f"{where}: input {name} must be a {want}, got {_type_of(value)} {value!r}")
    return problems


def check_secrets(given: Any, declared: dict, where: str) -> list[str]:
    if given == "inherit":
        return []
    given = given or {}
    problems = [f"{where}: required secret {name} is not passed" for name, spec in declared.items()
                if (spec or {}).get("required") and name not in given]
    problems += [f"{where}: secret {name} is not declared by the callee" for name in given if name not in declared]
    return problems


def check_caller(caller: dict, callee: dict, callee_ref: str) -> list[str]:
    """Problems for every job of ``caller`` that calls ``callee_ref``."""
    contract = workflow_contract(callee)
    problems = []
    jobs = caller.get("jobs", {})
    calling = [jid for jid, job in jobs.items() if job.get("uses") == callee_ref]
    for jid in calling:
        job = jobs[jid]
        where = f"job {jid}"
        problems += check_inputs(job.get("with") or {}, contract["inputs"], where)
        problems += check_secrets(job.get("secrets"), contract["secrets"], where)
        for key in ("runs-on", "steps"):
            if key in job:
                problems.append(f"{where}: a job that calls a reusable workflow cannot have {key}")
    text = yaml.safe_dump(caller)
    for jid in calling:
        for out in re.findall(rf"needs\.{re.escape(jid)}\.outputs\.([A-Za-z0-9_-]+)", text):
            if out not in contract["outputs"]:
                problems.append(f"needs.{jid}.outputs.{out} is read but the callee has no output {out}")
    return problems


def check_action_uses(workflow: dict, action: dict, action_ref: str) -> list[str]:
    """Problems for every step in ``workflow`` that uses the composite action at ``action_ref``."""
    declared = action.get("inputs") or {}
    problems = []
    for jid, job in (workflow.get("jobs") or {}).items():
        for i, step in enumerate(job.get("steps") or []):
            if step.get("uses") == action_ref:
                problems += check_inputs(step.get("with") or {}, declared, f"job {jid} step {i + 1}")
    return problems


def action_problems(action: dict) -> list[str]:
    """Rules for a composite action itself."""
    problems = []
    runs = action.get("runs") or {}
    if runs.get("using") != "composite":
        problems.append("runs.using must be composite")
    for i, step in enumerate(runs.get("steps") or []):
        if "run" in step and "shell" not in step:
            problems.append(f"step {i + 1}: a run step in a composite action needs shell:")
        if "run" in step and PASTED_INPUT.search(step["run"]):
            problems.append(f"step {i + 1}: inputs are pasted into the script; pass them through env:")
    for name, spec in (action.get("outputs") or {}).items():
        if "value" not in (spec or {}):
            problems.append(f"output {name} has no value: (composite outputs must map a step output)")
    return problems


def main(argv: list[str]) -> int:
    caller, callee = Path(argv[1]), Path(argv[2])
    ref = argv[3] if len(argv) > 3 else f"./.github/workflows/{callee.name}"
    problems = check_caller(load(caller), load(callee), ref)
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
