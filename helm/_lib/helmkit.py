"""Helpers the Helm lessons share: render, lint, validate, install and read release history.

Author: Animesh Kumar Dubey

Thin wrappers around the ``helm`` and ``kubeconform`` CLIs, so a test reads like
the commands you would type and a failure prints the command and its output.
Everything Kubernetes-side goes through ``testkit`` (kubectl, namespaces, waits).
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Iterable

import pytest

from testkit import IN_CI, need, parse_docs, sh

KUBE_VERSION = "1.34.0"


def helm(*args: str, check: bool = True, timeout: float = 900, cwd: Path | str | None = None):
    need("helm")
    return sh(["helm", *map(str, args)], check=check, timeout=timeout, cwd=cwd)


def template(chart: Path | str, release: str = "demo", namespace: str = "demo",
             values: Iterable[Path | str] = (), sets: dict | None = None,
             extra: Iterable[str] = (), check: bool = True):
    """``helm template``; returns the CompletedProcess (stdout is the rendered YAML)."""
    args = ["template", release, str(chart), "--namespace", namespace]
    for v in values:
        args += ["-f", str(v)]
    for k, v in (sets or {}).items():
        args += ["--set", f"{k}={v}"]
    return helm(*args, *extra, check=check)


def render(chart: Path | str, **kw) -> str:
    return template(chart, **kw).stdout


def render_docs(chart: Path | str, **kw) -> list[dict]:
    return parse_docs(render(chart, **kw))


def lint(chart: Path | str, values: Iterable[Path | str] = (), sets: dict | None = None,
         strict: bool = True, check: bool = True):
    args = ["lint", str(chart)]
    if strict:
        args.append("--strict")
    for v in values:
        args += ["-f", str(v)]
    for k, v in (sets or {}).items():
        args += ["--set", f"{k}={v}"]
    return helm(*args, check=check)


def kubeconform(manifests: str, crds: bool = False) -> str:
    """Validate rendered manifests against the Kubernetes JSON schemas (strict)."""
    need("kubeconform")
    args = ["kubeconform", "-strict", "-summary", "-kubernetes-version", KUBE_VERSION]
    if crds:
        args += ["-schema-location", "default", "-schema-location",
                 "https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/"
                 "{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json"]
    args.append("-")
    return sh(args, input=manifests, timeout=300).stdout


def copy_chart(src: Path, dst_root: Path) -> Path:
    """Copy a chart (or a folder of charts) to a temp dir, so dependency builds never write into the repo."""
    dst = dst_root / src.name
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.tgz", "Chart.lock", "tmpcharts*"))
    return dst


def release_name(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:5]}"


def history(release: str, namespace: str) -> list[dict]:
    return json.loads(helm("history", release, "-n", namespace, "-o", "json").stdout)


def docker_or_skip(image: str) -> None:
    """Pull ``image``; skip locally when the registry cannot be reached, fail in CI."""
    need("docker")
    if sh(["docker", "image", "inspect", image], check=False).returncode == 0:
        return
    pulled = sh(["docker", "pull", "-q", image], check=False, timeout=600)
    if pulled.returncode != 0:
        msg = f"cannot pull {image}: {pulled.stderr.strip()[:300]}"
        if IN_CI:
            pytest.fail(msg)
        pytest.skip(msg)


def docker_user_args() -> list[str]:
    """Run tool containers as the calling user, so files they write stay ours."""
    return ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []


def build_tree(charts: Path, dst: Path, order: Iterable[str]) -> Path:
    """Copy a folder of charts and run ``helm dependency build`` in ``order`` (leaves first).

    file:// dependencies are packaged from the source folder as it is, so a chart's own
    dependencies must be built before a parent packages it.
    """
    root = dst / charts.name
    shutil.copytree(charts, root, ignore=shutil.ignore_patterns("charts", "Chart.lock", "tmpcharts*"))
    for name in order:
        helm("dependency", "build", root / name)
    return root
