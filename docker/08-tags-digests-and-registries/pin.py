#!/usr/bin/env python3
"""Tags move, digests do not: resolve image tags to digests and find references that are not pinned.

Author: Animesh Kumar Dubey

    python3 pin.py parse  localhost:5000/orders:stable       # registry, repository, tag, digest
    python3 pin.py digest localhost:5000/orders:stable       # ask the registry: sha256:...
    python3 pin.py pin    localhost:5000/orders:stable       # localhost:5000/orders:stable@sha256:...
    python3 pin.py check  docker/                           # list FROM/image: lines without a digest

`digest` talks the registry HTTP API directly (HEAD /v2/<repo>/manifests/<tag>)
and supports registries without authentication, which is what a local
registry:3 is; for Docker Hub or a cloud registry use
`docker buildx imagetools inspect <ref>`, which handles the login.
"""

from __future__ import annotations

import hashlib
import re
import sys
import urllib.request
from pathlib import Path

DEFAULT_REGISTRY = "docker.io"
# Every manifest type a registry may hold for an image; asking for all of them stops the registry
# from converting an index into a single-platform manifest (which would change the digest).
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


def parse_ref(ref: str) -> dict:
    """Split an image reference the way Docker does: registry, repository, tag, digest."""
    name, _, digest = ref.partition("@")
    if digest and not DIGEST.match(digest):
        raise ValueError(f"bad digest in {ref!r}")
    first, slash, rest = name.partition("/")
    if slash and ("." in first or ":" in first or first == "localhost"):
        registry, path = first, rest
    else:
        registry, path = DEFAULT_REGISTRY, name
    last = path.rsplit("/", 1)[-1]
    tag = None
    if ":" in last:
        path, tag = path.rsplit(":", 1)
    if registry == DEFAULT_REGISTRY and "/" not in path:
        path = f"library/{path}"
    part = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
    if not re.fullmatch(rf"{part}(?:/{part})*", path):
        raise ValueError(f"bad repository in {ref!r}")
    if tag is not None and not re.fullmatch(r"[\w][\w.-]{0,127}", tag):
        raise ValueError(f"bad tag in {ref!r}")
    if tag is None and not digest:
        tag = "latest"  # what Docker assumes, and why an unqualified reference is a moving target
    return {"registry": registry, "repository": path, "tag": tag, "digest": digest or None}


def is_pinned(ref: str) -> bool:
    return parse_ref(ref)["digest"] is not None


def _url(ref: dict, what: str) -> str:
    host = ref["registry"]
    scheme = "http" if host.split(":")[0] in ("localhost", "127.0.0.1") else "https"
    return f"{scheme}://{host}/v2/{ref['repository']}/manifests/{what}"


def manifest(ref: str) -> tuple[str, bytes, str]:
    """(media type, raw bytes, digest header) of the manifest a reference points to."""
    r = parse_ref(ref)
    req = urllib.request.Request(_url(r, r["digest"] or r["tag"]), headers={"Accept": ACCEPT})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.headers["Content-Type"], resp.read(), resp.headers.get("Docker-Content-Digest", "")


def digest(ref: str) -> str:
    """The digest a tag points to right now (HEAD request; nothing is downloaded)."""
    r = parse_ref(ref)
    req = urllib.request.Request(_url(r, r["digest"] or r["tag"]), method="HEAD", headers={"Accept": ACCEPT})
    with urllib.request.urlopen(req, timeout=10) as resp:
        value = resp.headers["Docker-Content-Digest"]
    if not DIGEST.match(value or ""):
        raise ValueError(f"registry sent no digest for {ref}")
    return value


def verify(ref: str) -> str:
    """Download the manifest and check that its sha256 is the digest: what 'content-addressed' means."""
    _, body, header = manifest(ref)
    actual = "sha256:" + hashlib.sha256(body).hexdigest()
    wanted = parse_ref(ref)["digest"] or header
    if actual != wanted:
        raise ValueError(f"manifest hashes to {actual}, expected {wanted}")
    return actual


def pin(ref: str) -> str:
    """Keep the tag for humans, add the digest for machines: repo:tag@sha256:..."""
    base = ref.split("@", 1)[0]
    return f"{base}@{digest(ref)}"


REF_LINE = re.compile(r"^\s*(?:FROM(?:\s+--platform=\S+)?\s+(?P<from>\S+)|-?\s*image:\s*[\"']?(?P<image>[^\"'\s#]+))",
                      re.I)


def find_refs(text: str) -> list[str]:
    """Image references in a Dockerfile, compose file or Kubernetes manifest (stage names and ${VARS} skipped)."""
    stages, refs = set(), []
    for line in text.splitlines():
        m = REF_LINE.match(line)
        if not m:
            continue
        ref = m["from"] or m["image"]
        known = ref.lower() in stages  # before this line's own alias: FROM postgres AS postgres is an image
        if m["from"]:
            alias = re.search(r"\s+AS\s+(\S+)", line, re.I)
            if alias:
                stages.add(alias[1].lower())
        if known or ref == "scratch" or "$" in ref:
            continue
        refs.append(ref)
    return refs


def check(paths: list[Path]) -> list[tuple[str, str]]:
    """(file, reference) for every reference that is a tag only."""
    found = []
    for root in paths:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file() and (
            p.name.startswith("Dockerfile") or p.suffix in (".yaml", ".yml")) and "golden" not in p.parts)
        for f in files:
            found += [(str(f), r) for r in find_refs(f.read_text()) if not is_pinned(r)]
    return found


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "parse":
        print(parse_ref(args[0]))
    elif cmd == "digest":
        print(digest(args[0]))
    elif cmd == "pin":
        print(pin(args[0]))
    elif cmd == "verify":
        print(verify(args[0]))
    elif cmd == "check":
        hits = check([Path(a) for a in args])
        for f, r in hits:
            print(f"{f}: {r}")
        print(f"{len(hits)} reference(s) pinned by tag only")
        return 1 if hits else 0
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
