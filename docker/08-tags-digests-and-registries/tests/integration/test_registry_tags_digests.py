"""A real registry: push, move a tag, and show that a digest keeps pointing at the same bytes.

Author: Animesh Kumar Dubey

Starts registry:3.1.4 on a free localhost port (Docker allows plain HTTP to
localhost), pushes two builds of the Go orders service, and cleans up.
"""

import hashlib
import json
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

from dockerlib import MULTI_STAGE, ORDERS, build
from testkit import free_port, need, sh, wait_http

LESSON = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LESSON))
import pin  # noqa: E402

pytestmark = pytest.mark.integration
REGISTRY_IMAGE = "registry:3.1.4"


@pytest.fixture(scope="module")
def registry():
    need("docker")
    name, port = f"cdt-registry-{uuid.uuid4().hex[:8]}", free_port()
    # The image's own config turns deletes on; production registries usually keep them off.
    sh(["docker", "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:5000",
        "-e", "REGISTRY_STORAGE_DELETE_ENABLED=false", REGISTRY_IMAGE])
    try:
        wait_http(f"http://127.0.0.1:{port}/v2/", timeout=60)
        yield f"localhost:{port}"
    finally:
        sh(["docker", "rm", "-f", "-v", name], check=False)  # -v: the image's VOLUME /var/lib/registry too


def push(local: str, remote: str) -> str:
    """Tag, push, and return the digest docker push reported."""
    sh(["docker", "tag", local, remote])
    out = sh(["docker", "push", remote], timeout=600).stdout
    return [w for w in out.split() if w.startswith("sha256:")][-1]


def version_of(ref: str) -> str:
    port = free_port()
    name = f"cdt-v-{uuid.uuid4().hex[:8]}"
    sh(["docker", "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:8080", ref])
    try:
        _, body = wait_http(f"http://127.0.0.1:{port}/version", timeout=60)
        return json.loads(body)["version"]
    finally:
        sh(["docker", "rm", "-f", name], check=False)


@pytest.fixture(scope="module")
def releases(registry):
    """Push 1.0.0 as :1.0.0 and :stable, then 2.0.0 as :2.0.0 and :stable again (the tag moves)."""
    repo = f"{registry}/orders"
    out = {}
    for v in ("1.0.0", "2.0.0"):
        local = f"cdt-docker/orders-go:08-{v}"
        build(local, ORDERS / "go", MULTI_STAGE / "go" / "Dockerfile", build_args={"VERSION": v})
        before = pin.digest(f"{repo}:stable") if v != "1.0.0" else None
        out[v] = {"pushed": push(local, f"{repo}:{v}"), "stable_before": before}
        push(local, f"{repo}:stable")
        out[v]["stable_after"] = pin.digest(f"{repo}:stable")
    return repo, out


def test_push_reports_the_digest_the_registry_serves(releases):
    repo, out = releases
    for v, r in out.items():
        assert pin.digest(f"{repo}:{v}") == r["pushed"]


def test_stable_moved_but_the_version_tags_did_not(releases):
    repo, out = releases
    d1, d2 = out["1.0.0"]["pushed"], out["2.0.0"]["pushed"]
    assert d1 != d2
    assert out["1.0.0"]["stable_after"] == d1
    assert out["2.0.0"]["stable_before"] == d1 and out["2.0.0"]["stable_after"] == d2
    tags = json.loads(urllib.request.urlopen(f"http://{repo.split('/')[0]}/v2/orders/tags/list").read())
    assert sorted(tags["tags"]) == ["1.0.0", "2.0.0", "stable"]


def test_digest_is_the_sha256_of_the_manifest_bytes(releases):
    repo, out = releases
    for r in out.values():
        _, body, header = pin.manifest(f"{repo}@{r['pushed']}")
        assert header == r["pushed"] == "sha256:" + hashlib.sha256(body).hexdigest()
        assert pin.verify(f"{repo}@{r['pushed']}") == r["pushed"]


def test_pull_by_old_digest_still_runs_the_old_release(releases):
    repo, out = releases
    d1 = out["1.0.0"]["pushed"]
    for v in ("1.0.0", "2.0.0"):
        sh(["docker", "rmi", "-f", f"cdt-docker/orders-go:08-{v}", f"{repo}:{v}", f"{repo}:stable"], check=False)
    sh(["docker", "pull", f"{repo}@{d1}"], timeout=600)
    sh(["docker", "pull", f"{repo}:stable"], timeout=600)
    assert version_of(f"{repo}@{d1}") == "1.0.0", "a digest is pinned forever"
    assert version_of(f"{repo}:stable") == "2.0.0", "a tag is whatever was pushed last"
    pinned = pin.pin(f"{repo}:stable")
    assert pinned == f"{repo}:stable@{out['2.0.0']['pushed']}"
    assert version_of(pinned) == "2.0.0", "with tag@digest Docker uses the digest and ignores the tag"


def test_registry_with_deletes_off_refuses_to_remove_a_digest(releases):
    repo, out = releases
    host, name = repo.split("/", 1)
    req = urllib.request.Request(f"http://{host}/v2/{name}/manifests/{out['1.0.0']['pushed']}", method="DELETE")
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(req)
    assert err.value.code == 405
    assert pin.digest(f"{repo}@{out['1.0.0']['pushed']}") == out["1.0.0"]["pushed"]


def test_a_tag_and_digest_that_disagree_go_by_the_digest(releases):
    repo, out = releases
    mixed = f"{repo}:2.0.0@{out['1.0.0']['pushed']}"
    assert version_of(mixed) == "1.0.0"


def test_dockerfile_pinned_builds_and_serves(registry):
    tag = "cdt-docker/orders-go:08-pinned"
    build(tag, ORDERS / "go", LESSON / "Dockerfile.pinned", build_args={"VERSION": "pinned"})
    assert version_of(tag) == "pinned"
