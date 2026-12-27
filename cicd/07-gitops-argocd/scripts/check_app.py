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
import re
import sys
from pathlib import Path

import yaml


# Kinds without a namespace in Kubernetes 1.37 that a chart or an overlay may contain.
CLUSTER_SCOPED = set("""APIService CSIDriver CertificateSigningRequest ClusterRole ClusterRoleBinding ClusterTrustBundle
    CustomResourceDefinition DeviceClass FlowSchema IngressClass MutatingAdmissionPolicy MutatingAdmissionPolicyBinding
    MutatingWebhookConfiguration Namespace Node PersistentVolume PriorityClass PriorityLevelConfiguration RuntimeClass
    ServiceCIDR StorageClass ValidatingAdmissionPolicy ValidatingAdmissionPolicyBinding ValidatingWebhookConfiguration
    VolumeAttributesClass""".split())


def _match(pattern: str, value: str) -> bool:
    return pattern == "*" or fnmatch.fnmatchcase(value, pattern)


def _match_url(pattern: str, url: str) -> bool:
    """A repository pattern: * stops at a slash, ** does not, and a lone * is every repository."""
    parts = re.split(r"(\*\*|\*|\?)", pattern)
    regex = "".join({"**": ".*", "*": "[^/]*", "?": "[^/]"}.get(p, re.escape(p)) for p in parts)
    return pattern == "*" or re.fullmatch(regex, url) is not None


def _hit(pattern: str, value: str, match=_match) -> bool:
    """A pattern that starts with ! matches everything except the rest of it."""
    return not match(pattern[1:], value) if pattern.startswith("!") else match(pattern, value)


def repo_allowed(patterns: list[str] | None, repo: str) -> bool:
    """One pattern must match and no ! pattern may name the repository."""
    hits = [(p, _hit(p, repo, _match_url)) for p in patterns or []]
    return any(hit for _, hit in hits) and all(hit for p, hit in hits if p.startswith("!"))


def destination_allowed(items: list[dict] | None, server: str, namespace: str) -> bool:
    """One entry must match both fields; an entry whose ! pattern names this server or namespace refuses it."""
    allowed = False
    for item in items or []:
        want = (item.get("server", ""), item.get("namespace", ""))
        on_server, in_namespace = _hit(want[0], server), _hit(want[1], namespace)
        if on_server and in_namespace:
            allowed = True
        elif (in_namespace and want[0].startswith("!")) or (on_server and want[1].startswith("!")):
            return False
    return allowed


def kind_allowed(rules: list[dict] | None, group: str, kind: str) -> bool:
    return any(_match(r.get("group", ""), group) and _match(r.get("kind", ""), kind) for r in rules or [])


def problems(app: dict, project: dict, rendered: list[dict]) -> list[str]:
    out = []
    spec, pspec = app["spec"], project["spec"]
    if spec.get("project") != project["metadata"]["name"]:
        out.append(f"application uses project {spec.get('project')}, not {project['metadata']['name']}")
    repo = spec["source"]["repoURL"]
    if not repo_allowed(pspec.get("sourceRepos"), repo):
        out.append(f"repository {repo} is not in the project's sourceRepos")
    dest = spec["destination"]
    if not destination_allowed(pspec.get("destinations"), dest.get("server", ""), dest.get("namespace", "")):
        out.append(f"destination {dest.get('server')} {dest.get('namespace')} is not in the project's destinations")
    for obj in rendered:
        group = obj["apiVersion"].split("/")[0] if "/" in obj["apiVersion"] else ""
        scope = "cluster" if obj["kind"] in CLUSTER_SCOPED and "namespace" not in obj["metadata"] else "namespace"
        rules = pspec.get(f"{scope}ResourceWhitelist")
        # Without a list, Argo CD allows every namespaced kind and no cluster-scoped one.
        if not (kind_allowed(rules, group, obj["kind"]) or (rules is None and scope == "namespace")):
            out.append(f"{obj['kind']} {obj['metadata']['name']} is not allowed by the project's resource whitelist")
        elif kind_allowed(pspec.get(f"{scope}ResourceBlacklist"), group, obj["kind"]):
            out.append(f"{obj['kind']} {obj['metadata']['name']} is on the project's resource blacklist")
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
