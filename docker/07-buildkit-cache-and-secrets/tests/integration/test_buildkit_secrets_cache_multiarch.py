"""Secrets that leave no trace, cache mounts that survive a rebuild, and one build for two CPU architectures.

Author: Animesh Kumar Dubey

Needs Docker with BuildKit (buildx). The multi-arch test makes a temporary
docker-container builder when the default builder cannot export several
platforms, and removes it afterwards.
"""

import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

from dockerlib import ORDERS, build, build_steps, history, inspect
from testkit import _local_proxy_args, free_port, need, sh, wait_http

LESSON = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LESSON))
import scan_image  # noqa: E402

pytestmark = pytest.mark.integration
TOKEN = f"cdt-token-{secrets.token_hex(12)}"


@pytest.fixture(scope="module")
def token_file(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("secret") / "index_token"
    path.write_text(TOKEN)
    return path


@pytest.fixture(scope="module")
def good_image(token_file, tmp_path_factory) -> str:
    # The secret is not part of the cache key: on a warm cache the RUN would not see this run's token,
    # and looking for it would prove nothing. A changed requirements.txt makes the RUN happen.
    ctx = tmp_path_factory.mktemp("good") / "python"
    shutil.copytree(ORDERS / "python", ctx)
    with (ctx / "requirements.txt").open("a") as f:
        f.write(f"# scanned build {time.time_ns()}\n")
    tag = "cdt-docker/orders-python:07"
    log = build(tag, ctx, LESSON / "Dockerfile", extra=["--secret", f"id=index_token,src={token_file}"])
    assert f"index token present: {len(TOKEN)} bytes" in log, "the RUN saw this run's token"
    return tag


@pytest.fixture(scope="module")
def leaky_image() -> tuple[str, str]:
    tag = "cdt-docker/leaky:07"
    return tag, build(tag, LESSON, LESSON / "Dockerfile.leaky", build_args={"INDEX_TOKEN": TOKEN})


def save(tag: str, dest: Path) -> Path:
    sh(["docker", "save", "-o", str(dest), tag], timeout=300)
    return dest


def test_secret_mount_leaves_no_trace_in_history_config_or_layers(good_image, tmp_path):
    assert not [h["CreatedBy"] for h in history(good_image) if TOKEN in h["CreatedBy"]]
    assert "INDEX_TOKEN" not in json.dumps(inspect(good_image)["Config"])
    assert scan_image.scan(str(save(good_image, tmp_path / "good.tar")), TOKEN) == []


def test_the_secret_did_reach_the_build_step(token_file, tmp_path):
    # A fresh context, so the step cannot come from the layer cache: the echo proves the RUN saw the value.
    ctx = tmp_path / "ctx"
    shutil.copytree(ORDERS / "python", ctx)
    with (ctx / "requirements.txt").open("a") as f:
        f.write(f"# rebuild {TOKEN[-6:]}\n")
    log = build("cdt-docker/orders-python:07-check", ctx, LESSON / "Dockerfile",
                extra=["--secret", f"id=index_token,src={token_file}"])
    assert f"index token present: {len(TOKEN)} bytes" in log
    assert TOKEN not in log, "BuildKit does not print secret values"


def test_build_fails_without_the_required_secret(tmp_path):
    ctx = tmp_path / "ctx"
    shutil.copytree(ORDERS / "python", ctx)
    (ctx / "requirements.txt").write_text((ctx / "requirements.txt").read_text() + f"# {time.time_ns()}\n")
    with pytest.raises(AssertionError, match="secret index_token: not found"):
        build("cdt-docker/orders-python:07-nosecret", ctx, LESSON / "Dockerfile")


def test_leaky_image_exposes_the_token_three_ways(leaky_image, tmp_path):
    leaky_image, log = leaky_image
    assert "SecretsUsedInArgOrEnv" in log, "BuildKit's own build check warns, but the build still succeeds"
    created_by = [h["CreatedBy"] for h in history(leaky_image) if TOKEN in h["CreatedBy"]]
    assert created_by, "build arg recorded in history"
    assert f"INDEX_TOKEN={TOKEN}" in inspect(leaky_image)["Config"]["Env"]
    hits = scan_image.scan(str(save(leaky_image, tmp_path / "leaky.tar")), TOKEN)
    assert any(h.startswith("layer ") and h.endswith("root/.netrc") for h in hits), hits
    assert any(h.startswith("blob ") for h in hits), hits
    run = sh(["docker", "run", "--rm", leaky_image, "sh", "-c", "test -e /root/.netrc; echo $?"])
    assert run.stdout.strip() == "1", "the file looks deleted, yet its layer still holds it"


def test_pip_cache_mount_survives_a_requirements_change(token_file, tmp_path):
    ctx = tmp_path / "ctx"
    shutil.copytree(ORDERS / "python", ctx)
    secret = ["--secret", f"id=index_token,src={token_file}"]
    for n in (1, 2):
        (ctx / "requirements.txt").write_text((ctx / "requirements.txt").read_text() + f"# change {n} {time.time_ns()}\n")
        log = build("cdt-docker/orders-python:07-cache", ctx, LESSON / "Dockerfile", extra=secret)
    wheels = len([line for line in (ORDERS / "python" / "requirements.txt").read_text().splitlines()
                  if "==" in line and not line.startswith("#")])
    assert log.count("Using cached") >= wheels, "second install read every wheel from the cache mount"


def test_go_module_cache_mount_means_no_downloads_on_rebuild(tmp_path):
    ctx = tmp_path / "ctx"
    shutil.copytree(ORDERS / "go", ctx)
    for n in (1, 2):
        with (ctx / "go.mod").open("a") as f:
            f.write(f"// change {n} {time.time_ns()}\n")
        log = build("cdt-docker/orders-go:07-build", ctx, LESSON / "Dockerfile.multiarch", target="build")
    step = [s for s in build_steps(log) if "go mod download" in s["step"]]
    assert step and not step[0]["cached"], "the step really ran"
    assert "# get https://" not in log


# ---------------------------------------------------------------------------
# multi-arch
# ---------------------------------------------------------------------------
PLATFORMS = {"linux/amd64", "linux/arm64"}
ELF_MACHINE = {62: "amd64", 183: "arm64"}  # e_machine: EM_X86_64, EM_AARCH64


def _buildx(args: list[str], builder: str | None) -> subprocess.CompletedProcess:
    cmd = ["docker", "buildx", "build", "--progress=plain", *(["--builder", builder] if builder else []), *args]
    return sh(cmd + _local_proxy_args() + [str(ORDERS / "go")], check=False, timeout=1800)


@pytest.fixture(scope="module")
def oci_tar(tmp_path_factory) -> Path:
    need("docker")
    dest = tmp_path_factory.mktemp("oci") / "orders-multiarch.tar"
    args = ["--platform", ",".join(sorted(PLATFORMS)), "-f", str(LESSON / "Dockerfile.multiarch"),
            "--output", f"type=oci,dest={dest}"]
    proc = _buildx(args, None)
    if proc.returncode != 0:
        # The classic image store cannot export a multi-platform image; a docker-container builder can.
        name = f"cdt-docker-07-{os.getpid()}"
        sh(["docker", "buildx", "create", "--name", name, "--driver", "docker-container"])
        try:
            proc = _buildx(args, name)
        finally:
            sh(["docker", "buildx", "rm", "--force", name], check=False)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-4000:]
    return dest


def _blob(tar: tarfile.TarFile, digest: str) -> bytes:
    return tar.extractfile(f"blobs/{digest.replace(':', '/')}").read()


def _manifest_list(tar: tarfile.TarFile) -> dict:
    index = json.loads(tar.extractfile("index.json").read())
    top = index["manifests"][0]
    if top["mediaType"].endswith("index.v1+json"):
        return json.loads(_blob(tar, top["digest"]))
    return index


def test_oci_tar_holds_one_manifest_list_for_amd64_and_arm64(oci_tar):
    with tarfile.open(oci_tar) as tar:
        manifests = _manifest_list(tar)["manifests"]
    platforms = {f"{m['platform']['os']}/{m['platform']['architecture']}" for m in manifests
                 if m["platform"]["os"] != "unknown"}  # unknown/unknown entries are build attestations
    assert platforms == PLATFORMS


def _binary(oci: Path, arch: str, dest: Path) -> Path:
    """Pull /orders for one architecture out of the OCI tar."""
    import gzip
    import io
    with tarfile.open(oci) as tar:
        entry = [m for m in _manifest_list(tar)["manifests"] if m["platform"]["architecture"] == arch][0]
        manifest = json.loads(_blob(tar, entry["digest"]))
        for layer in reversed(manifest["layers"]):
            data = _blob(tar, layer["digest"])
            data = gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
            with tarfile.open(fileobj=io.BytesIO(data)) as lt:
                if "orders" in lt.getnames():
                    dest.write_bytes(lt.extractfile("orders").read())
                    dest.chmod(0o755)
                    return dest
    raise AssertionError(f"/orders not found for {arch}")


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
def test_each_platform_got_a_binary_for_its_own_cpu(oci_tar, tmp_path, arch):
    head = _binary(oci_tar, arch, tmp_path / f"orders-{arch}").read_bytes()[:20]
    assert head[:4] == b"\x7fELF"
    assert ELF_MACHINE[int.from_bytes(head[18:20], "little")] == arch


def test_arm64_binary_serves_the_contract_under_qemu(oci_tar, tmp_path):
    if not Path("/proc/sys/fs/binfmt_misc/qemu-aarch64").exists():
        pytest.skip("no QEMU binfmt handler for arm64 (CI registers one with docker/setup-qemu-action)")
    binary = _binary(oci_tar, "arm64", tmp_path / "orders-arm64")
    port = free_port()
    proc = subprocess.Popen([str(binary)], env={**os.environ, "PORT": str(port), "APP_VERSION": "arm64"},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        status, body = wait_http(f"http://127.0.0.1:{port}/version", timeout=60)
        assert status == 200 and json.loads(body)["version"] == "arm64"
    finally:
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=30) == 0
