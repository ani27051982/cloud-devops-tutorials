#!/usr/bin/env python3
"""Look for a string in every part of a saved image: config, history, and the files of every layer.

Author: Animesh Kumar Dubey

    docker save my/image:tag -o image.tar
    python3 docker/07-buildkit-cache-and-secrets/scan_image.py image.tar 'the-token-value'

Layers are tar files, gzip-compressed or not; files deleted in a later layer
are still inside the layer that added them, so this finds those too.
Exit code 1 when the string is found.
"""

from __future__ import annotations

import gzip
import io
import sys
import tarfile


def _members(data: bytes):
    """Yield (name, bytes) of a tar archive given as bytes (gzip handled)."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar:
                if m.isfile():
                    yield m.name, tar.extractfile(m).read()
    except tarfile.ReadError:
        return


def scan(image_tar: str, needle: str) -> list[str]:
    """Where ``needle`` occurs: 'blob <name>' for JSON (config, manifests), 'layer <blob>:<file>' for files."""
    found, raw = [], needle.encode()
    with tarfile.open(image_tar) as outer:
        for m in outer:
            if not m.isfile():
                continue
            data = outer.extractfile(m).read()
            files = list(_members(data))
            if files:
                found += [f"layer {m.name}:{name}" for name, body in files if raw in body]
            elif raw in data:
                found.append(f"blob {m.name}")
    return found


def main(argv: list[str]) -> int:
    hits = scan(argv[0], argv[1])
    for hit in hits:
        print(hit)
    print(f"{len(hits)} place(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
