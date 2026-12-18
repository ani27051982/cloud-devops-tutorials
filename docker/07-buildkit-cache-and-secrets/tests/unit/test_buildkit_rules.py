"""Rules for build secrets, cache mounts and cross-compiling, checked on the Dockerfiles without Docker.

Author: Animesh Kumar Dubey
"""

import io
import json
import re
import tarfile
from pathlib import Path

import pytest

from dockerlib import instructions, is_exact_tag, stages

LESSON = Path(__file__).resolve().parents[2]
SECRET_WORDS = re.compile(r"TOKEN|PASSWORD|SECRET|API_KEY|CREDENTIAL", re.I)

import sys  # noqa: E402  (the scanner lives next to the Dockerfiles)

sys.path.insert(0, str(LESSON))
import scan_image  # noqa: E402


def mounts(args: str) -> list[dict]:
    return [dict(kv.split("=", 1) if "=" in kv else (kv, "true") for kv in m.split(","))
            for m in re.findall(r"--mount=(\S+)", args)]


def secret_leaks(path: Path) -> list[str]:
    """Places where a Dockerfile hands a secret-looking value to the image instead of a secret mount."""
    leaks = []
    for kind, args in instructions(path):
        if kind in ("ARG", "ENV") and SECRET_WORDS.search(args.split("=", 1)[0]):
            leaks.append(f"{kind} {args.split('=', 1)[0]}")
        if kind in ("COPY", "ADD") and SECRET_WORDS.search(args):
            leaks.append(f"{kind} writes a secret into a layer")
    return leaks


def test_good_dockerfile_has_no_secret_arg_or_env():
    assert secret_leaks(LESSON / "Dockerfile") == []


def test_leaky_dockerfile_is_caught_three_ways():
    assert secret_leaks(LESSON / "Dockerfile.leaky") == [
        "ARG INDEX_TOKEN", "COPY writes a secret into a layer", "ENV INDEX_TOKEN"]


def test_secret_and_cache_mounts_are_on_the_install_step():
    runs = [a for k, a in stages(LESSON / "Dockerfile")[0]["instructions"] if k == "RUN" and "--mount" in a]
    assert len(runs) == 1
    by_type = {m["type"]: m for m in mounts(runs[0])}
    assert by_type["secret"] == {"type": "secret", "id": "index_token", "env": "INDEX_TOKEN", "required": "true"}
    assert by_type["cache"]["target"] == "/root/.cache/pip"
    assert "pip install" in runs[0] and "--no-cache-dir" not in runs[0], "the cache mount replaces --no-cache-dir"


def test_runtime_stage_never_sees_the_secret():
    final = stages(LESSON / "Dockerfile")[-1]["instructions"]
    assert all("secret" not in a for _, a in final)
    assert ("COPY", "--from=build /opt/venv /opt/venv") in final


def test_multiarch_build_stage_runs_on_the_build_platform():
    build, runtime = stages(LESSON / "Dockerfile.multiarch")
    assert build["base"] == "golang:1.27"
    first = instructions(LESSON / "Dockerfile.multiarch")[0]
    assert first[1].startswith("--platform=$BUILDPLATFORM ")
    compile_ = [a for k, a in build["instructions"] if k == "RUN" and "go build" in a][0]
    assert "GOOS=$TARGETOS" in compile_ and "GOARCH=$TARGETARCH" in compile_ and "CGO_ENABLED=0" in compile_
    assert not [k for k, _ in runtime["instructions"] if k == "RUN"], "a RUN in the final stage would need QEMU"


@pytest.mark.parametrize("name", ["Dockerfile", "Dockerfile.leaky", "Dockerfile.multiarch"])
def test_bases_are_pinned_and_entrypoints_exec_form(name):
    for st in stages(LESSON / name):
        assert is_exact_tag(st["base"]), st["base"]
    ep = [a for k, a in instructions(LESSON / name) if k in ("ENTRYPOINT", "CMD")]
    assert ep and all(isinstance(json.loads(a), list) for a in ep)


def _tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def test_scanner_finds_a_token_in_a_deleted_file_and_in_the_config(tmp_path):
    import gzip
    layer = gzip.compress(_tar({"root/.netrc": b"password s3cr3t-value"}))
    image = tmp_path / "image.tar"
    image.write_bytes(_tar({"blobs/sha256/aa": layer, "blobs/sha256/bb": b'{"Env":["T=s3cr3t-value"]}',
                            "blobs/sha256/cc": _tar({"etc/hostname": b"nothing"})}))
    assert scan_image.scan(str(image), "s3cr3t-value") == ["layer blobs/sha256/aa:root/.netrc", "blob blobs/sha256/bb"]
    assert scan_image.scan(str(image), "absent") == []
    assert scan_image.main([str(image), "s3cr3t-value"]) == 1
