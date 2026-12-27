"""Helpers the CI/CD lessons share: load workflows, lint them, and check the section's rules.

Author: Animesh Kumar Dubey

Each lesson keeps its example workflows in ``<lesson>/workflows`` and its composite
actions in ``<lesson>/actions`` (so they never run on this repository's pushes).
``actionlint_lesson`` copies them into a throwaway repository laid out the way
GitHub expects (``.github/workflows``, ``.github/actions``) and runs actionlint
there, so local reusable workflows and actions are resolved and type-checked.

The rules (``rule_problems``) are the ones every workflow in this repository follows:
read-only default permissions, actions pinned to a major version or a commit SHA,
a concurrency group, a timeout on every job, a pinned runner image, container and
service images pinned by tag or digest, and no
untrusted event text expanded inside a shell script.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml

from testkit import kubectl_json, need, sh

PINNED_ACTION = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@(v\d+|[0-9a-f]{40})$")
PINNED_DOCKER = re.compile(r"^docker://[^:@\s]+(:[A-Za-z0-9_.-]+|@sha256:[0-9a-f]{64})$")
# Text an outsider writes, anywhere inside one ${{ }}: also in a function call or after ||.
_IN_EXPR = r"(?:(?!\}\}).)*?"
UNTRUSTED = re.compile(
    r"\$\{\{" + _IN_EXPR + r"\bgithub\.(head_ref|event\.(issue|pull_request|comment|review|review_comment|pages|commits|"
    r"head_commit|discussion|workflow_run)\b" + _IN_EXPR +
    r"\.(title|body|message|name|email|label|ref|head_ref|head_branch|default_branch|page_name)\b)", re.S)
READ_ONLY = {"read", "none"}


def load_workflow(path: Path | str) -> dict:
    """Parse a workflow; YAML 1.1 reads the key ``on`` as True, so put it back."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if True in data:
        data["on"] = data.pop(True)
    return data


def lesson_workflows(lesson: Path) -> list[Path]:
    return sorted([*(lesson / "workflows").glob("*.yml"), *(lesson / "workflows").glob("*.yaml")])


def triggers(wf: dict) -> dict:
    on = wf.get("on", {})
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {k: None for k in on}
    return on


def is_reusable_only(wf: dict) -> bool:
    return set(triggers(wf)) == {"workflow_call"}


def sandbox(lesson: Path, dst: Path, workflows: list[Path] | None = None) -> Path:
    """Lay a lesson out as a repository: workflows/ -> .github/workflows, actions/ -> .github/actions."""
    (dst / ".github" / "workflows").mkdir(parents=True)
    (dst / ".git").mkdir()  # actionlint looks for a repository root
    for wf in workflows if workflows is not None else lesson_workflows(lesson):
        shutil.copy(wf, dst / ".github" / "workflows" / wf.name)
    if (lesson / "actions").is_dir():
        shutil.copytree(lesson / "actions", dst / ".github" / "actions")
    return dst


def actionlint(repo: Path, check: bool = False):
    """Run actionlint in ``repo`` (it lints .github/workflows and resolves local actions)."""
    exe = need("actionlint")
    return sh([exe, "-no-color", "-oneline"], cwd=repo, check=check, timeout=300)


def actionlint_lesson(lesson: Path, workflows: list[Path] | None = None):
    with tempfile.TemporaryDirectory() as tmp:
        return actionlint(sandbox(lesson, Path(tmp), workflows))


def uses_of(wf: dict) -> list[str]:
    out = []
    for job in wf.get("jobs", {}).values():
        if "uses" in job:
            out.append(job["uses"])
        for step in job.get("steps", []) or []:
            if "uses" in step:
                out.append(step["uses"])
    return out


def run_scripts(wf: dict) -> list[tuple[str, str]]:
    """(job id, script) for every run: step."""
    return [(jid, step["run"]) for jid, job in wf.get("jobs", {}).items()
            for step in job.get("steps", []) or [] if "run" in step]


def pinned(ref: str) -> bool:
    if ref.startswith("./"):
        return True
    if ref.startswith("docker://"):
        return bool(PINNED_DOCKER.match(ref)) and not ref.endswith(":latest")
    return bool(PINNED_ACTION.match(ref))


IMAGE_TAG = re.compile(r"^[a-z0-9][a-z0-9./_-]*(:[A-Za-z0-9_.-]+)?(@sha256:[0-9a-f]{64})?$")


def image_pinned(image: str) -> bool:
    """An image reference with an exact tag (not latest) or a digest."""
    m = IMAGE_TAG.match(image)
    if not m or not (m.group(1) or m.group(2)):
        return False
    return m.group(1) != ":latest" or bool(m.group(2))


def job_images(job: dict) -> list[str]:
    """Images of a job's container and service containers.

    For an expression such as ``cond && 'postgres:17.12' || ''`` the candidates are the
    quoted literals that follow ``&&`` or ``||`` (the values it can produce).
    """
    refs = []
    container = job.get("container")
    if container:
        refs.append(container if isinstance(container, str) else container.get("image", ""))
    for svc in (job.get("services") or {}).values():
        refs.append(svc if isinstance(svc, str) else svc.get("image", ""))
    images = []
    for ref in refs:
        ref = str(ref)
        if "${{" in ref:
            images += [lit for lit in re.findall(r"(?:&&|\|\|)\s*'([^']*)'", ref) if lit]
        elif ref:
            images.append(ref)
    return images


def write_permissions(perms: Any) -> set[str]:
    if perms in (None, {}):
        return set()
    if isinstance(perms, str):
        return {"*"} if perms == "write-all" else set()
    return {scope for scope, level in perms.items() if level not in READ_ONLY}


def rule_problems(wf: dict, allowed_writes: dict[str, set[str]] | None = None) -> list[str]:
    """Every rule this repository's workflows follow; an empty list means compliant.

    ``allowed_writes`` maps a job id to the write scopes that job may have (default: none).
    """
    allowed_writes = allowed_writes or {}
    problems = []
    if "permissions" not in wf:
        problems.append("no top-level permissions: the default token may be read-write")
    elif write_permissions(wf["permissions"]):
        problems.append(f"top-level permissions grant write: {sorted(write_permissions(wf['permissions']))}")
    if "concurrency" not in wf and not is_reusable_only(wf):
        problems.append("no concurrency group: two runs for one ref can race")
    for jid, job in wf.get("jobs", {}).items():
        extra = write_permissions(job.get("permissions")) - allowed_writes.get(jid, set())
        if extra:
            problems.append(f"job {jid} grants write it does not need: {sorted(extra)}")
        if "uses" in job:          # a call to a reusable workflow: no runner, no steps, no timeout key
            if not pinned(job["uses"]):
                problems.append(f"job {jid} calls an unpinned workflow: {job['uses']}")
            continue
        if "timeout-minutes" not in job:
            problems.append(f"job {jid} has no timeout-minutes (the default is 360)")
        runs_on = str(job.get("runs-on", ""))
        if "latest" in runs_on:
            problems.append(f"job {jid} runs on a moving image: {runs_on}")
        for image in job_images(job):
            if not image_pinned(image):
                problems.append(f"job {jid} uses an unpinned container image: {image}")
        for step in job.get("steps", []) or []:
            if "uses" in step and not pinned(step["uses"]):
                problems.append(f"job {jid} uses an unpinned action: {step['uses']}")
            if "run" in step and UNTRUSTED.search(step["run"]):
                problems.append(f"job {jid} expands untrusted event text inside run: (use env: instead)")
    return problems


def needs_graph(wf: dict) -> dict[str, list[str]]:
    graph = {}
    for jid, job in wf.get("jobs", {}).items():
        needs = job.get("needs", [])
        graph[jid] = sorted([needs] if isinstance(needs, str) else needs)
    return graph


def levels(graph: dict[str, list[str]]) -> list[list[str]]:
    """Jobs grouped by the earliest wave they can start in (Kahn's algorithm); raises on a cycle."""
    remaining, done, out = dict(graph), set(), []
    while remaining:
        ready = sorted(j for j, deps in remaining.items() if set(deps) <= done)
        if not ready:
            raise ValueError(f"cycle in needs: {sorted(remaining)}")
        out.append(ready)
        done |= set(ready)
        for j in ready:
            remaining.pop(j)
    return out


def output_problems(wf: dict, lesson: Path | None = None) -> list[str]:
    """Check the data flow between jobs: needs.X.outputs.Y and job outputs that read steps.Z.outputs.Y."""
    problems = []
    jobs = wf.get("jobs", {})
    text = yaml.safe_dump(wf)
    for job_id, out in re.findall(r"needs\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)", text):
        if out not in (jobs.get(job_id, {}).get("outputs") or {}):
            problems.append(f"needs.{job_id}.outputs.{out} is read but job {job_id} has no output {out}")
    for jid, job in jobs.items():
        for name, expr in (job.get("outputs") or {}).items():
            m = re.search(r"steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)", str(expr))
            if not m:
                continue
            step = next((s for s in job.get("steps", []) if s.get("id") == m.group(1)), None)
            if step is None:
                problems.append(f"job {jid} output {name} reads step {m.group(1)}, which does not exist")
                continue
            script = re.search(r"(cicd/[\w./-]+\.(?:sh|py))", step.get("run", ""))
            if lesson is not None and script:
                body = (lesson.parents[1] / script.group(1)).read_text()
                if f"{m.group(2)}=" not in body:
                    problems.append(f"{script.group(1)} never writes {m.group(2)}= to GITHUB_OUTPUT")
    return problems


def load_module(path: Path, name: str | None = None):
    """Import a lesson's script by path under a unique name (lessons have scripts with the same file name)."""
    import importlib.util

    name = name or "cicd_" + "_".join(path.with_suffix("").parts[-3:]).replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def shellcheck(*scripts: Path) -> subprocess.CompletedProcess:
    """shellcheck on a lesson's scripts (installed on GitHub's Ubuntu runners; skipped on a laptop without it)."""
    return subprocess.run([need("shellcheck"), "--severity=style", *map(str, scripts)], text=True, capture_output=True)


KUBE_VERSION = "1.34.0"
CRD_CATALOG = "https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"


def kubeconform(manifests: str, crds: bool = False) -> str:
    """Validate manifests against the Kubernetes JSON schemas (strict); crds=True adds the community CRD catalog."""
    args = [need("kubeconform"), "-strict", "-summary", "-kubernetes-version", KUBE_VERSION]
    if crds:
        args += ["-schema-location", "default", "-schema-location", CRD_CATALOG]
    args.append("-")
    return sh(args, input=manifests, timeout=300).stdout


def kustomize_build(path: Path) -> str:
    return sh([need("kustomize"), "build", str(path)], timeout=300).stdout


def wait_until(check, timeout: float = 180, interval: float = 2, what: str = "condition"):
    """Poll ``check()`` until it returns a truthy value; return it, or fail with the last value seen."""
    import time

    deadline, last = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        last = check()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}; last value: {last!r}")


def wait_established(crd: str, timeout: float = 60, interval: float = 1) -> None:
    """Wait until the API server serves ``crd``.

    ``kubectl wait --for=condition=Established`` fails at once when it reads the CRD before the API server has
    written the first condition, so right after an ``apply`` read the status and ask again until it is there.
    """
    def check() -> bool:
        conditions = (kubectl_json("get", f"crd/{crd}").get("status") or {}).get("conditions") or []
        return any(c["type"] == "Established" and c["status"] == "True" for c in conditions)

    wait_until(check, timeout, interval, f"crd/{crd} to be Established")
