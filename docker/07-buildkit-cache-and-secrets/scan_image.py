#!/usr/bin/env python3
"""Look for a string in every part of a saved image: config, history, and the files of every layer.

Author: Animesh Kumar Dubey

    docker save my/image:tag -o image.tar
    python3 docker/07-buildkit-cache-and-secrets/scan_image.py image.tar 'the-token-value'

Layers are tar files, gzip-compressed or not; files deleted in a later layer
are still inside the layer that added them, so this finds those too.
JSON is searched as written and with its escapes undone (Docker writes & as \\u0026).
Exit code 1 when the string is found, 2 when a layer cannot be read (zstd):
"not found" would be a guess.
"""

from __future__ import annotations

import gzip
import io
import json
import sys
import tarfile


def _unpack(name: str, data: bytes) -> bytes:
    """The bytes of a blob without its compression; refuses what the standard library cannot read."""
    if data[:4] == b"\x28\xb5\x2f\xfd":
        raise ValueError(f"{name}: zstd layer, rebuild with compression=gzip to scan it")
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def _json_strings(data: bytes):
    """Every key and value of a JSON blob with the escapes undone; nothing for other blobs."""
    try:
        todo = [json.loads(data)]
    except ValueError:
        return
    while todo:
        x = todo.pop()
        if isinstance(x, str):
            yield x
        elif isinstance(x, (list, dict)):
            todo += [*x, *(x.values() if isinstance(x, dict) else ())]


def _members(data: bytes):
    """Yield (name, bytes) of a tar archive given as bytes."""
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
            data = _unpack(m.name, outer.extractfile(m).read())
            files = list(_members(data))
            if files:
                found += [f"layer {m.name}:{name}" for name, body in files if raw in body]
            elif raw in data or any(needle in text for text in _json_strings(data)):
                found.append(f"blob {m.name}")
    return found


def main(argv: list[str]) -> int:
    try:
        hits = scan(argv[0], argv[1])
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    for hit in hits:
        print(hit)
    print(f"{len(hits)} place(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
