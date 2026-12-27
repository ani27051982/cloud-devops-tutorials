"""Helpers the Terraform lessons share: run terraform/tofu in a throwaway copy, normalise plans, start Moto.

Author: Animesh Kumar Dubey

Every integration and plan-based regression test follows the same shape::

    wd = workdir(LESSON)                 # a copy in tmp_path, never the repo itself
    tf = TF(wd)                          # terraform (or TF(wd, "tofu"))
    tf.init()
    plan = tf.plan_json("-var", "environment=dev")
    tf.apply()

* **Plugin cache.** ``TF_PLUGIN_CACHE_DIR`` (default ``~/.terraform.d/plugin-cache``) is shared
  by every test, so each provider is downloaded once per CI run (and cached between runs by
  the workflow). The lessons commit no ``.terraform.lock.hcl`` (see terraform/README.md), so
  ``TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE=1`` lets ``init`` link from the cache instead
  of downloading again only to compute checksums for a lock file that is thrown away.
* **No registry, no test.** ``init`` needs registry.terraform.io (or registry.opentofu.org).
  ``require_registry()`` skips on a laptop that cannot reach it and fails in CI (``CI=true``).
* **Plans as data.** ``normalise_plan()`` keeps what a reviewer reads in a plan (address,
  actions, the values the configuration sets, outputs) and drops versions, timestamps and
  everything that is "known after apply", so the result can be compared with a golden file.
"""

from __future__ import annotations

import contextlib
import difflib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

import pytest

from testkit import IN_CI, docker_run, golden, need, sh, wait_http

SECTION = Path(__file__).resolve().parent.parent
TERRAFORM_VERSION = "1.17.3"
TOFU_VERSION = "1.13.2"
MOTO_IMAGE = "motoserver/moto:5.2.7"
CONFTEST_IMAGE = "openpolicyagent/conftest:v0.71.1"
CHECKOV_IMAGE = "bridgecrew/checkov:3.4.15"
AWS_CLI_IMAGE = "amazon/aws-cli:2.44.3"
REGISTRIES = {"terraform": "https://registry.terraform.io/.well-known/terraform.json",
              "tofu": "https://registry.opentofu.org/.well-known/terraform.json"}

# Files and folders never copied into a working directory.
_IGNORE = shutil.ignore_patterns(".terraform", "terraform.tfstate*", "*.tfplan", "tfplan", "out",
                                 "tests", "docs", "__pycache__", ".pytest_cache", "terraform.tfstate.d",
                                 ".apply-in-progress", "README.md", "Makefile")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
def plugin_cache() -> Path:
    path = Path(os.environ.get("TF_PLUGIN_CACHE_DIR") or Path.home() / ".terraform.d" / "plugin-cache")
    path.mkdir(parents=True, exist_ok=True)
    return path


_REACHABLE: dict[str, bool] = {}


def require_registry(binary: str = "terraform") -> None:
    """Skip (laptop) or carry on (CI) depending on whether the provider registry answers."""
    if IN_CI:
        return
    if binary not in _REACHABLE:
        try:
            with urllib.request.urlopen(REGISTRIES[binary], timeout=8) as r:
                _REACHABLE[binary] = r.status == 200
        except (urllib.error.URLError, OSError, ValueError):
            _REACHABLE[binary] = False
    if not _REACHABLE[binary]:
        pytest.skip(f"{REGISTRIES[binary].split('/')[2]} is not reachable, so `{binary} init` cannot run here")


def copy_config(src: Path, dst: Path) -> Path:
    """Copy a lesson folder into ``dst`` without state, plans, tests, docs or ``.terraform``."""
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=_IGNORE)
    return dst


def swap_config(dst: Path, src: Path) -> Path:
    """Replace the ``*.tf`` files in ``dst`` with ``src``'s, keeping state, ``.terraform`` and ``out/``.

    This is what a ``git checkout`` of a refactored configuration does to a working directory.
    """
    for f in [*dst.glob("*.tf"), *dst.glob("*.tofu")]:
        f.unlink()
    shutil.copytree(src, dst, ignore=_IGNORE, dirs_exist_ok=True)
    return dst


def flat(text: str) -> str:
    """Collapse whitespace and the diagnostic frame (│ ╷ ╵) so a wrapped message is one line.

    Terraform wraps diagnostics at 78 columns when stdout is not a terminal and prefixes
    every line with "│ ", so a long error message would otherwise be split mid-sentence.
    """
    for ch in "│╷╵":
        text = text.replace(ch, " ")
    return " ".join(text.split())


# ---------------------------------------------------------------------------
# running terraform / tofu
# ---------------------------------------------------------------------------
class TF:
    """``terraform`` (or ``tofu``) bound to one working directory."""

    def __init__(self, cwd: Path, binary: str = "terraform", env: dict | None = None):
        self.cwd = Path(cwd)
        self.binary = binary
        self.env = {
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
            "CHECKPOINT_DISABLE": "1",
            "TF_PLUGIN_CACHE_DIR": str(plugin_cache()),
            "TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE": "1",
            "PWD": str(self.cwd),
            **(env or {}),
        }

    def run(self, *args: str, check: bool = True, timeout: float = 900, env: dict | None = None) -> subprocess.CompletedProcess:
        need(self.binary)
        return sh([self.binary, *args], cwd=self.cwd, check=check, timeout=timeout, env={**self.env, **(env or {})})

    def popen(self, *args: str, env: dict | None = None) -> subprocess.Popen:
        """Start a long command (``apply``) in the background; the caller waits for it."""
        need(self.binary)
        return subprocess.Popen([self.binary, *args], cwd=self.cwd, env={**os.environ, **self.env, **(env or {})},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def init(self, *args: str) -> subprocess.CompletedProcess:
        require_registry(self.binary)
        return self.run("init", "-input=false", "-no-color", *args)

    def plan_json(self, *args: str, out: str = "tfplan") -> dict:
        self.run("plan", "-input=false", "-no-color", f"-out={out}", *args)
        return json.loads(self.run("show", "-json", out).stdout)

    def plan_exit(self, *args: str) -> tuple[int, str]:
        """``plan -detailed-exitcode``: 0 no changes, 1 error, 2 changes. Returns (code, flat output)."""
        p = self.run("plan", "-input=false", "-no-color", "-detailed-exitcode", *args, check=False)
        return p.returncode, flat(p.stdout + p.stderr)

    def apply(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return self.run("apply", "-input=false", "-no-color", "-auto-approve", *args, check=check)

    def destroy(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return self.run("destroy", "-input=false", "-no-color", "-auto-approve", *args, check=check)

    def outputs(self) -> dict:
        return {k: v["value"] for k, v in json.loads(self.run("output", "-json").stdout).items()}

    def state_list(self) -> list[str]:
        return sorted(line for line in self.run("state", "list").stdout.splitlines() if line.strip())

    def show_json(self) -> dict:
        return json.loads(self.run("show", "-json").stdout)


# ---------------------------------------------------------------------------
# plans as data
# ---------------------------------------------------------------------------
def _module_config(config: dict, module_address: str | None) -> dict:
    """The configuration block of ``module.a["x"].module.b`` (instance keys removed)."""
    node = config.get("root_module", {})
    if not module_address:
        return node
    for name in re.findall(r"module\.([A-Za-z0-9_-]+)", module_address):
        node = node.get("module_calls", {}).get(name, {}).get("module", {})
    return node


def _configured_keys(plan: dict, change: dict) -> set[str]:
    module = _module_config(plan.get("configuration", {}), change.get("module_address"))
    for res in module.get("resources", []):
        if res.get("mode") == change.get("mode") and res.get("type") == change["type"] and res.get("name") == change["name"]:
            return set(res.get("expressions", {}))
    return set()


def _scalar(v: Any) -> bool:
    if isinstance(v, (str, int, float, bool)):
        return True
    if isinstance(v, list):
        return all(isinstance(i, (str, int, float, bool)) for i in v)
    if isinstance(v, dict):
        return all(isinstance(i, (str, int, float, bool)) for i in v.values())
    return False


def _marked(marks: Any) -> bool:
    """Is anything in a plan's ``after_sensitive`` value marked? A list is marked per element: ``[false, true]``."""
    if isinstance(marks, dict):
        return any(_marked(m) for m in marks.values())
    if isinstance(marks, list):
        return any(_marked(m) for m in marks)
    return marks is True


def _after(plan: dict, c: dict) -> dict:
    ch = c["change"]
    after, unknown, sens = ch.get("after") or {}, ch.get("after_unknown") or {}, ch.get("after_sensitive") or {}
    out = {}
    for key in sorted(_configured_keys(plan, c)):
        if key not in after or after[key] is None or unknown.get(key) is True or not _scalar(after[key]):
            continue
        out[key] = "(sensitive)" if _marked(sens.get(key)) else after[key]
    return out


def normalise_plan(plan: dict, values: bool = True) -> dict:
    """A deterministic view of ``terraform show -json <plan>`` for golden files.

    Per resource: address, actions, why it is replaced, where it moved from, whether it
    is imported, and (``values=True``) the attribute values the configuration sets that
    are known at plan time. Nested blocks, provider defaults and computed values are
    left out on purpose: they change with provider versions, not with the lesson.
    """
    resources = []
    for c in plan.get("resource_changes", []):
        actions = c["change"]["actions"]
        entry: dict[str, Any] = {"address": c["address"], "actions": actions}
        if c.get("previous_address"):
            entry["previous_address"] = c["previous_address"]
        if c.get("action_reason"):
            entry["reason"] = c["action_reason"]
        if c["change"].get("importing"):
            entry["importing"] = True
        if values and actions != ["delete"]:
            entry["after"] = _after(plan, c)
        resources.append(entry)
    outputs = {}
    for name, ch in sorted((plan.get("output_changes") or {}).items()):
        if ch.get("after_sensitive"):
            value: Any = "(sensitive)"
        elif ch.get("after_unknown"):
            value = "(known after apply)"
        else:
            value = ch.get("after")
        outputs[name] = {"actions": ch["actions"], "value": value}
    # Scalar variables only: Terraform records a collection default as written, before type
    # conversion (optional attributes missing), so its JSON is an implementation detail.
    declared = plan.get("configuration", {}).get("root_module", {}).get("variables", {})
    variables = {}
    for k, v in sorted((plan.get("variables") or {}).items()):
        if declared.get(k, {}).get("sensitive"):
            variables[k] = "(sensitive)"
        elif isinstance(v.get("value"), (str, int, float, bool)):
            variables[k] = v["value"]
    return {"resource_changes": sorted(resources, key=lambda r: r["address"]),
            "output_changes": outputs, "variables": variables}


def actions(plan: dict) -> dict[str, list[str]]:
    """``{address: actions}`` for every resource change, no-ops included."""
    return {c["address"]: c["change"]["actions"] for c in plan.get("resource_changes", [])}


def changed(plan: dict) -> dict[str, list[str]]:
    """Only the resources the plan would touch (``no-op`` and ``read`` dropped)."""
    return {a: act for a, act in actions(plan).items() if act not in (["no-op"], ["read"])}


def drift(plan: dict) -> dict[str, list[str]]:
    """``{address: actions}`` of ``resource_drift``: what changed outside Terraform."""
    return {c["address"]: c["change"]["actions"] for c in plan.get("resource_drift", [])}


def golden_json(test_file: str, name: str, data: Any) -> None:
    """``testkit.golden`` plus a readable diff, and a copy of the actual value for CI artifacts."""
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    path = Path(test_file).resolve().parent / "golden" / name
    if os.environ.get("UPDATE_GOLDEN") != "1" and path.exists() and path.read_text(encoding="utf-8") != text:
        actual_dir = os.environ.get("TF_GOLDEN_ACTUAL_DIR")
        if actual_dir:
            lesson = Path(test_file).resolve().parents[2].name
            Path(actual_dir).mkdir(parents=True, exist_ok=True)
            (Path(actual_dir) / f"{lesson}--{name}").write_text(text, encoding="utf-8")
        diff = "".join(difflib.unified_diff(path.read_text(encoding="utf-8").splitlines(True), text.splitlines(True),
                                            f"golden/{name}", "actual"))
        print(diff)
    golden(test_file, name, data)


# ---------------------------------------------------------------------------
# Moto (AWS emulator) and other tool containers
# ---------------------------------------------------------------------------
@contextlib.contextmanager
def moto_server() -> Iterator[str]:
    """A Moto server on a free localhost port; yields ``http://127.0.0.1:<port>``."""
    with docker_run(MOTO_IMAGE, port=5000, name=None) as c:
        endpoint = f"http://127.0.0.1:{c['port']}"
        wait_http(f"{endpoint}/moto-api/", timeout=90)
        yield endpoint


def write_tfbackend(path: Path, endpoint: str) -> Path:
    """The per-run part of the S3 backend: the Moto endpoint and Moto's dummy credentials."""
    path.write_text(
        "# Generated by the tests: Moto on a random port.\n"
        f'endpoints  = {{ s3 = "{endpoint}" }}\n'
        'access_key = "test"\n'
        'secret_key = "test"\n', encoding="utf-8")
    return path


def docker_tool(image: str, mount: Path, args: list[str], check: bool = False, timeout: float = 600) -> subprocess.CompletedProcess:
    """Run a pinned tool image (conftest, checkov) with ``mount`` as its read-only working dir."""
    need("docker")
    return sh(["docker", "run", "--rm", "-v", f"{mount}:/src:ro", "-w", "/src", image, *args],
              check=check, timeout=timeout)


def aws_cli(endpoint: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """The AWS CLI against Moto, with Moto's dummy credentials (``--network host`` reaches 127.0.0.1)."""
    need("docker")
    return sh(["docker", "run", "--rm", "--network", "host", "-e", "AWS_ACCESS_KEY_ID=test",
               "-e", "AWS_SECRET_ACCESS_KEY=test", "-e", "AWS_DEFAULT_REGION=us-east-1", AWS_CLI_IMAGE,
               "--endpoint-url", endpoint, "--output", "json", *args], check=check, timeout=180)
