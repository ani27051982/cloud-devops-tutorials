"""Helpers shared by the kubernetes/ lessons, on top of tools/testkit.py.

Author: Animesh Kumar Dubey

* ``build`` renders a lesson's kustomization with the real ``kustomize`` binary,
  optionally into a namespace (through a throw-away overlay), so the tests apply
  exactly what the regression goldens show;
* ``kubeconform`` validates rendered YAML strictly against Kubernetes 1.34.0;
* ``lesson_namespace`` is ``testkit.namespace`` plus a dump of
  ``kubectl get all,events`` (and pod descriptions and logs) when the test fails;
* ``curl_loop`` runs an in-cluster load generator and counts HTTP status codes,
  which is how the rollout lessons prove "zero failed requests".
"""

from __future__ import annotations

import collections
import contextlib
import json
import os
import shutil
import tempfile
import textwrap
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest
import yaml

import testkit
from testkit import kubectl, kubectl_json, need, sh

SECTION = Path(__file__).resolve().parent.parent
K8S_VERSION = "1.34.0"
ORDERS_IMAGE = "orders:dev"
CURL_IMAGE = "curlimages/curl:8.11.1"
BUSYBOX_IMAGE = "busybox:1.37.0"
# JSON schemas for well-known CRDs (Gateway API, ...), used only by unit tests.
CRD_CATALOG = ("https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/"
               "{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json")


# ---------------------------------------------------------------------------
# rendering and static validation
# ---------------------------------------------------------------------------
def build(path: Path | str, namespace: str | None = None) -> str:
    """``kustomize build`` of ``path``; with ``namespace``, through an overlay that sets it."""
    need("kustomize")
    path = Path(path).resolve()
    if namespace is None:
        return sh(["kustomize", "build", str(path)]).stdout
    with tempfile.TemporaryDirectory(prefix="cdt-overlay-") as tmp:
        rel = os.path.relpath(path, tmp)  # kustomize refuses absolute paths to bases
        Path(tmp, "kustomization.yaml").write_text(
            "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\n"
            f"namespace: {namespace}\nresources:\n  - {rel}\n", encoding="utf-8")
        return sh(["kustomize", "build", tmp]).stdout


def docs(path: Path | str, namespace: str | None = None) -> list[dict]:
    return testkit.parse_docs(build(path, namespace))


def kubeconform(text: str, *, crd_catalog: bool = False, schema_dirs: tuple[Path, ...] = (),
                ignore_missing: bool = False) -> str:
    """Validate rendered YAML with ``kubeconform -strict`` for Kubernetes 1.34.0; return the summary."""
    need("kubeconform")
    cache = Path(tempfile.gettempdir()) / "cdt-kubeconform-cache"
    cache.mkdir(exist_ok=True)
    cmd = ["kubeconform", "-strict", "-summary", "-kubernetes-version", K8S_VERSION, "-cache", str(cache),
           "-schema-location", "default"]
    if crd_catalog:
        cmd += ["-schema-location", CRD_CATALOG]
    for d in schema_dirs:
        cmd += ["-schema-location", str(Path(d)) + "/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"]
    if ignore_missing:
        cmd += ["-ignore-missing-schemas"]
    out = sh([*cmd, "-"], input=text, check=False, timeout=180)
    assert out.returncode == 0, f"kubeconform failed:\n{out.stdout}\n{out.stderr}"
    assert "Invalid: 0, Errors: 0" in out.stdout, out.stdout
    return out.stdout.strip()


def crd_to_schema_dir(crd: dict, dest: Path) -> Path:
    """Write kubeconform JSON schemas for every served version of ``crd`` under ``dest``.

    Strict like kubeconform's own converter: objects with properties reject unknown fields.
    """
    group, kind = crd["spec"]["group"], crd["spec"]["names"]["kind"].lower()

    def strict(node: Any) -> Any:
        if isinstance(node, dict):
            node = {k: strict(v) for k, v in node.items() if not k.startswith("x-kubernetes-")}
            if node.get("type") == "object" and "properties" in node and "additionalProperties" not in node:
                node["additionalProperties"] = False
        elif isinstance(node, list):
            node = [strict(v) for v in node]
        return node

    for version in crd["spec"]["versions"]:
        schema = strict(version["schema"]["openAPIV3Schema"])
        schema.setdefault("properties", {})
        schema["properties"].update({"apiVersion": {"type": "string"}, "kind": {"type": "string"},
                                     "metadata": {"type": "object"}})
        out = dest / group / f"{kind}_{version['name']}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(schema, indent=1), encoding="utf-8")
    return dest


def containers(doc: dict) -> list[dict]:
    """The containers of a Deployment, StatefulSet, Job, CronJob or Pod."""
    spec = doc["spec"]
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    if doc["kind"] != "Pod":
        spec = spec["template"]["spec"]
    return spec["containers"]


def pod_spec(doc: dict) -> dict:
    spec = doc["spec"]
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    return spec if doc["kind"] == "Pod" else spec["template"]["spec"]


# ---------------------------------------------------------------------------
# cluster helpers
# ---------------------------------------------------------------------------
def dump_state(ns: str, limit: int = 30000) -> str:
    """What a human would type first when a test fails: resources, events, descriptions, logs."""
    parts = []
    for args in (["get", "all,pvc,networkpolicy,pdb,hpa,ingress,configmap", "-n", ns, "-o", "wide"],
                 ["get", "events", "-n", ns, "--sort-by=.lastTimestamp"],
                 ["describe", "pods", "-n", ns]):
        p = kubectl(*args, check=False, timeout=60)
        parts.append(f"$ kubectl {' '.join(args)}\n{p.stdout}{p.stderr}")
    pods = kubectl("get", "pods", "-n", ns, "-o", "name", check=False, timeout=60).stdout.split()
    for pod in pods[:12]:
        p = kubectl("logs", "-n", ns, pod, "--all-containers", "--tail=40", check=False, timeout=60)
        parts.append(f"$ kubectl logs -n {ns} {pod} --all-containers --tail=40\n{p.stdout}{p.stderr}")
    text = "\n".join(parts)
    return text if len(text) <= limit else text[:limit // 2] + "\n[...]\n" + text[-limit // 2:]


@contextlib.contextmanager
def lesson_namespace(prefix: str) -> Iterator[str]:
    """A fresh namespace; on failure the error carries the namespace's state."""
    with testkit.namespace(prefix) as ns:
        try:
            yield ns
        except (Exception, pytest.fail.Exception) as e:  # noqa: B902 - Failed is a BaseException
            raise AssertionError(f"{e}\n\n===== state of namespace {ns} =====\n{dump_state(ns)}") from e


def apply_kustomize(ns: str, path: Path | str) -> str:
    """Render ``path`` into ``ns`` and apply it; return the rendered YAML."""
    text = build(path, namespace=ns)
    testkit.apply_text(ns, text)
    return text


def wait_until(fn: Callable[[], Any], timeout: float, what: str, interval: float = 3) -> Any:
    """Call ``fn`` until it returns something truthy; fail with ``what`` and the last value."""
    deadline, last = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        try:
            last = fn()
        except (AssertionError, OSError) as e:  # a kubectl or HTTP call that failed this time
            last = str(e).splitlines()[0]
        else:
            if last:
                return last
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what} (last: {last!r})")


def wait_established(crd: str, timeout: float = 120, interval: float = 1) -> None:
    """Wait until the API server serves ``crd``.

    ``kubectl wait --for=condition=Established`` fails at once when it reads the CRD before the API server has
    written the first condition, so right after an ``apply`` read the status and ask again until it is there.
    """
    def established() -> bool:
        conditions = (kubectl_json("get", f"crd/{crd}").get("status") or {}).get("conditions") or []
        return any(c["type"] == "Established" and c["status"] == "True" for c in conditions)

    wait_until(established, timeout, f"crd/{crd} to be Established", interval)


def jsonpath(ns: str, what: str, path: str) -> str:
    return kubectl("get", "-n", ns, what, "-o", f"jsonpath={path}", timeout=60).stdout


def copy_lesson_dir(src: Path, dest: Path) -> Path:
    """Copy a manifest folder so a test can change a file without touching the repo."""
    shutil.copytree(src, dest)
    return dest


# ---------------------------------------------------------------------------
# in-cluster load
# ---------------------------------------------------------------------------
def curl_loop(ns: str, url: str, seconds: int, loops: int = 3, pause: float = 0.05,
              labels: dict | None = None, max_time: int = 2) -> str:
    """Start a Pod that runs ``loops`` parallel curl loops against ``url`` for ``seconds``.

    Every request prints its status code on one line (``000`` = no answer at all).
    Returns the pod name; read the result with ``curl_loop_result``.
    """
    name = f"load-{uuid.uuid4().hex[:6]}"
    script = textwrap.dedent(f"""\
        end=$(( $(date +%s) + {seconds} ))
        worker() {{
          while [ "$(date +%s)" -lt "$end" ]; do
            curl -s -o /dev/null -m {max_time} -w '%{{http_code}}\\n' "{url}"
            sleep {pause}
          done
        }}
        for i in $(seq {loops}); do worker & done
        wait
        echo DONE
        """)
    pod = {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "labels": {"app.kubernetes.io/name": "load", **(labels or {})}},
        "spec": {"restartPolicy": "Never", "terminationGracePeriodSeconds": 1,
                 "containers": [{"name": "curl", "image": CURL_IMAGE, "imagePullPolicy": "IfNotPresent",
                                 "command": ["sh", "-c", script]}]},
    }
    testkit.apply_text(ns, yaml.safe_dump(pod))
    testkit.wait_for(ns, f"pod/{name}", "condition=Ready", timeout="120s")
    return name


def curl_loop_result(ns: str, name: str, timeout: int = 300) -> collections.Counter:
    """Wait for a ``curl_loop`` pod to finish; return a Counter of status codes."""
    testkit.wait_for(ns, f"pod/{name}", "jsonpath={.status.phase}=Succeeded", timeout=f"{timeout}s")
    out = kubectl("logs", "-n", ns, name, timeout=60).stdout
    assert "DONE" in out, f"load pod {name} did not finish its loops:\n{out[-2000:]}"
    return collections.Counter(line.strip() for line in out.splitlines() if line.strip() and line != "DONE")


def curl_once(ns: str, url: str, labels: dict | None = None, timeout_s: int = 5) -> int:
    """testkit.kubectl_run_curl: a one-off curl pod; 0 means the request got an answer."""
    return testkit.kubectl_run_curl(ns, url, labels=labels, timeout_s=timeout_s)


def http_probe(ns: str, url: str, labels: dict | None = None, timeout_s: int = 3) -> tuple[str, int]:
    """One request from a throwaway Pod in ``ns`` with ``labels``; returns (HTTP code, curl exit code).

    ``("200", 0)`` reached the service; ``("000", 28)`` timed out (a dropped
    connection); ``("000", 6)`` could not resolve the name; ``("000", 7)`` was refused.
    The Pod always succeeds, so a blocked request is a result, not a test error.
    """
    name = f"probe-{uuid.uuid4().hex[:6]}"
    pod = {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "labels": {"app.kubernetes.io/name": "probe", **(labels or {})}},
        "spec": {"restartPolicy": "Never", "terminationGracePeriodSeconds": 1,
                 "automountServiceAccountToken": False,
                 "containers": [{"name": "curl", "image": CURL_IMAGE, "imagePullPolicy": "IfNotPresent",
                                 "command": ["sh", "-c",
                                             f'code=$(curl -s -o /dev/null -m {timeout_s} -w "%{{http_code}}" "{url}");'
                                             ' echo "result $code $?"']}]},
    }
    testkit.apply_text(ns, yaml.safe_dump(pod))
    try:
        testkit.wait_for(ns, f"pod/{name}", "jsonpath={.status.phase}=Succeeded", timeout="120s")
        out = kubectl("logs", "-n", ns, name, timeout=60).stdout
    finally:
        kubectl("delete", "pod", "-n", ns, name, "--wait=false", check=False, timeout=60)
    line = next((ln for ln in out.splitlines() if ln.startswith("result ")), None)
    assert line, f"probe pod {name} printed no result:\n{out[-1000:]}"
    _, code, rc = line.split()
    return code, int(rc)
