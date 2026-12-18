"""Integration tests for the build-scan-push lesson: push to a local registry, scan with Trivy, SBOM with Syft.

Author: Animesh Kumar Dubey

The image is orders:dev (CI builds it before the tests; on a laptop it is built if
missing). Every command is the one the workflow runs, with the same pinned images.
The Trivy test checks that a JSON report comes out and that the gate can read it;
it does not assert a vulnerability count, which changes every week.
"""

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest
import requests

import cicdkit
from testkit import docker_build, free_port, need, wait_http

LESSON = Path(__file__).resolve().parents[2]
ROOT = LESSON.parents[1]
WF = cicdkit.load_workflow(LESSON / "workflows" / "build-scan-push.yml")
TRIVY, SYFT = WF["env"]["TRIVY_IMAGE"], WF["env"]["SYFT_IMAGE"]
REGISTRY = "registry:3.1.4"


def docker(*args: str, check: bool = True, timeout: float = 600) -> subprocess.CompletedProcess:
    return subprocess.run([need("docker"), *args], text=True, capture_output=True, check=check, timeout=timeout)


def pull_or_skip(image: str) -> None:
    if docker("image", "inspect", image, check=False).returncode == 0:
        return
    if docker("pull", image, check=False).returncode != 0:
        if os.environ.get("CI"):
            pytest.fail(f"cannot pull {image}")
        pytest.skip(f"cannot pull {image} here")


@pytest.fixture(scope="module")
def image_tar(tmp_path_factory):
    if docker("image", "inspect", "orders:dev", check=False).returncode != 0:
        docker_build("orders:dev", ROOT / "apps" / "orders" / "go")
    work = tmp_path_factory.mktemp("work")
    work.chmod(0o777)            # the scanner containers run as this user, but be safe with rootless setups
    docker("save", "orders:dev", "-o", str(work / "orders.tar"))
    return work


def test_push_every_tag_to_a_registry():
    pull_or_skip(REGISTRY)
    if docker("image", "inspect", "orders:dev", check=False).returncode != 0:
        docker_build("orders:dev", ROOT / "apps" / "orders" / "go")
    port = free_port()
    name = f"c05-registry-{uuid.uuid4().hex[:6]}"
    docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:5000", REGISTRY)
    try:
        wait_http(f"http://127.0.0.1:{port}/v2/", timeout=60)
        repo = f"localhost:{port}/orders"
        tags = f"{repo}:main\n{repo}:sha-0123456\n"
        out = subprocess.run([str(LESSON / "scripts" / "push-tags.sh"), "orders:dev"], env={**os.environ, "TAGS": tags},
                             text=True, capture_output=True, timeout=300)
        assert out.returncode == 0, out.stdout + out.stderr
        lines = [l.split() for l in out.stdout.splitlines() if l.startswith("pushed ")]
        assert [l[1] for l in lines] == [f"{repo}:main", f"{repo}:sha-0123456"]
        assert lines[0][2].startswith("sha256:") and lines[0][2] == lines[1][2], "two tags, one manifest"
        listed = requests.get(f"http://127.0.0.1:{port}/v2/orders/tags/list", timeout=10).json()
        assert sorted(listed["tags"]) == ["main", "sha-0123456"]
        empty = subprocess.run([str(LESSON / "scripts" / "push-tags.sh"), "orders:dev"], env={**os.environ, "TAGS": "\n"},
                               text=True, capture_output=True)
        assert empty.returncode == 1 and "TAGS had no image names" in empty.stderr
    finally:
        docker("rm", "-f", name, check=False)
        for tag in ("main", "sha-0123456"):
            docker("rmi", f"localhost:{port}/orders:{tag}", check=False)


def test_trivy_report_and_gate(image_tar, tmp_path):
    pull_or_skip(TRIVY)
    cache = tmp_path / "trivy-cache"
    cache.mkdir()
    run = docker("run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{image_tar}:/work",
                 "-v", f"{cache}:/cache", TRIVY, "image", "--cache-dir", "/cache", "--input", "/work/orders.tar",
                 "--scanners", "vuln", "--ignore-unfixed", "--format", "json", "--output", "/work/trivy.json",
                 check=False, timeout=900)
    if run.returncode != 0 and not os.environ.get("CI") and "DB" in run.stderr:
        pytest.skip("the Trivy vulnerability database cannot be downloaded here")
    assert run.returncode == 0, run.stderr[-3000:]
    report = json.loads((image_tar / "trivy.json").read_text())
    assert report["SchemaVersion"] == 2
    assert report["ArtifactType"] == "container_image"
    assert any(r.get("Type") == "gobinary" for r in report["Results"]), "Trivy found the Go binary in the image"
    gate = subprocess.run(["python3", str(LESSON / "scripts" / "trivy_gate.py"), str(image_tar / "trivy.json"),
                           "--fail-on", "CRITICAL", "--ignore-unfixed", "--allowlist", str(LESSON / "allowlist.yaml")],
                          text=True, capture_output=True)
    assert gate.returncode in (0, 1), gate.stderr
    assert "| CRITICAL | HIGH | MEDIUM | LOW | UNKNOWN |" in gate.stdout
    assert gate.stdout.strip().splitlines()[-1].startswith("gate: ")


def test_syft_sbom(image_tar):
    pull_or_skip(SYFT)
    # As a non-root user Syft cannot write the image's /tmp or /.cache: give it both under /work.
    for sub in ("tmp", "cache"):
        (image_tar / sub).mkdir(exist_ok=True)
    run = docker("run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "SYFT_CHECK_FOR_APP_UPDATE=false",
                 "-e", "TMPDIR=/work/tmp", "-e", "XDG_CACHE_HOME=/work/cache",
                 "-v", f"{image_tar}:/work", SYFT,
                 "scan", "docker-archive:/work/orders.tar", "-o", "spdx-json=/work/sbom.spdx.json", check=False)
    assert run.returncode == 0, run.stderr[-3000:]
    sbom = json.loads((image_tar / "sbom.spdx.json").read_text())
    assert sbom["spdxVersion"].startswith("SPDX-2.")
    names = {p["name"] for p in sbom["packages"]}
    assert "github.com/jackc/pgx/v5" in names, "the Go module the binary was built with is listed"
