#!/usr/bin/env python3
"""Offline checks that an Argo CD Application can sync under its AppProject, before Argo CD finds out.

Author: Animesh Kumar Dubey

Argo CD refuses to sync an Application whose source repository, destination or
resource kinds its project does not allow, and it says so only in the
Application's status, after it is applied. This script checks the same rules from
the files: the repoURL is in sourceRepos, the destination is in destinations, every
kind that the source renders is allowed, and the sync policy is what the lesson
expects (automated, prune, self-heal, a branch rather than HEAD).

    check_app.py <application.yaml> <project.yaml> <rendered manifests.yaml>
"""

from __future__ import annotations

import fnmatch
import sys
from pathlib import Path

import yaml


def _match(pattern: str, value: str) -> bool:
    return pattern == "*" or fnmatch.fnmatchcase(value, pattern)


def kind_allowed(rules: list[dict] | None, group: str, kind: str) -> bool:
    return any(_match(r.get("group", ""), group) and _match(r.get("kind", ""), kind) for r in rules or [])


def problems(app: dict, project: dict, rendered: list[dict]) -> list[str]:
    out = []
    spec, pspec = app["spec"], project["spec"]
    if spec.get("project") != project["metadata"]["name"]:
        out.append(f"application uses project {spec.get('project')}, not {project['metadata']['name']}")
    repo = spec["source"]["repoURL"]
    if not any(_match(p, repo) for p in pspec.get("sourceRepos") or []):
        out.append(f"repository {repo} is not in the project's sourceRepos")
    dest = spec["destination"]
    if not any(_match(d.get("server", ""), dest.get("server", "")) and _match(d.get("namespace", ""), dest.get("namespace", ""))
               for d in pspec.get("destinations") or []):
        out.append(f"destination {dest.get('server')} {dest.get('namespace')} is not in the project's destinations")
    for obj in rendered:
        group = obj["apiVersion"].split("/")[0] if "/" in obj["apiVersion"] else ""
        namespaced = "namespace" in obj.get("metadata", {}) or obj["kind"] not in ("Namespace", "ClusterRole", "ClusterRoleBinding",
                                                                                    "CustomResourceDefinition")
        rules = pspec.get("namespaceResourceWhitelist") if namespaced else pspec.get("clusterResourceWhitelist")
        if rules is not None and not kind_allowed(rules, group, obj["kind"]):
            out.append(f"{obj['kind']} {obj['metadata']['name']} is not allowed by the project's resource whitelist")
        if obj.get("metadata", {}).get("namespace") not in (None, dest.get("namespace")):
            out.append(f"{obj['kind']} {obj['metadata']['name']} names namespace {obj['metadata']['namespace']}")
    automated = (spec.get("syncPolicy") or {}).get("automated")
    if not automated:
        out.append("sync is manual: changes in Git wait for a person")
    else:
        if not automated.get("selfHeal"):
            out.append("selfHeal is off: manual changes in the cluster stay")
        if not automated.get("prune"):
            out.append("prune is off: objects deleted from Git stay in the cluster")
    if spec["source"].get("targetRevision", "HEAD") == "HEAD":
        out.append("targetRevision HEAD follows whatever branch the server calls default; name the branch")
    return out


def main(argv: list[str]) -> int:
    app = yaml.safe_load(Path(argv[1]).read_text(encoding="utf-8"))
    project = yaml.safe_load(Path(argv[2]).read_text(encoding="utf-8"))
    rendered = [d for d in yaml.safe_load_all(Path(argv[3]).read_text(encoding="utf-8")) if d]
    found = problems(app, project, rendered)
    for p in found:
        print(p)
    if not found:
        print(f"{app['metadata']['name']}: can sync {len(rendered)} object(s) under project {project['metadata']['name']}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
