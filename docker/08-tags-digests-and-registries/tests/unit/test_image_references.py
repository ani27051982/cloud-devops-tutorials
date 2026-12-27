"""How Docker reads an image reference, and which references in a file are pinned by digest.

Author: Animesh Kumar Dubey
"""

import sys
from pathlib import Path

import pytest

LESSON = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(LESSON))
import pin  # noqa: E402

D = "sha256:" + "a" * 64


@pytest.mark.parametrize("ref, want", [
    ("busybox", ("docker.io", "library/busybox", "latest", None)),
    ("busybox:1.37.0", ("docker.io", "library/busybox", "1.37.0", None)),
    ("bitnami/redis:8.2", ("docker.io", "bitnami/redis", "8.2", None)),
    ("gcr.io/distroless/static-debian12:nonroot", ("gcr.io", "distroless/static-debian12", "nonroot", None)),
    ("localhost:5000/orders", ("localhost:5000", "orders", "latest", None)),
    ("localhost/orders:1.0.0", ("localhost", "orders", "1.0.0", None)),
    (f"localhost:5000/orders@{D}", ("localhost:5000", "orders", None, D)),
    (f"golang:1.27@{D}", ("docker.io", "library/golang", "1.27", D)),
    ("ghcr.io/org/team/orders:v2", ("ghcr.io", "org/team/orders", "v2", None)),
    ("my__app--api:1", ("docker.io", "library/my__app--api", "1", None)),
])
def test_parse_ref(ref, want):
    got = pin.parse_ref(ref)
    assert (got["registry"], got["repository"], got["tag"], got["digest"]) == want


@pytest.mark.parametrize("bad", ["Orders:1", "a___b:1", "a..b:1", "orders@sha256:abc", "orders:-bad", "orders@md5:" + "a" * 32])
def test_parse_ref_rejects_bad_references(bad):
    with pytest.raises(ValueError):
        pin.parse_ref(bad)


def test_local_registries_use_http_and_others_https():
    assert pin._url(pin.parse_ref("localhost:5000/orders:1"), "1") == "http://localhost:5000/v2/orders/manifests/1"
    assert pin._url(pin.parse_ref("ghcr.io/o/r:1"), "1") == "https://ghcr.io/v2/o/r/manifests/1"


def test_find_refs_skips_stage_names_scratch_and_variables():
    text = """FROM --platform=$BUILDPLATFORM golang:1.27 AS build
FROM build AS test
FROM scratch
FROM ${BASE}
services:
  db:
    image: postgres:17.12
  app:
    image: "${ORDERS_IMAGE:-orders:dev}"
containers:
  - image: ghcr.io/o/orders@%s
""" % D
    assert pin.find_refs(text) == ["golang:1.27", "postgres:17.12", f"ghcr.io/o/orders@{D}"]


def test_find_refs_keeps_an_image_whose_stage_has_the_same_name():
    # A stage name is known only to the FROM lines after it, so this first line pulls postgres:latest.
    assert pin.find_refs("FROM postgres AS postgres\nFROM postgres\n") == ["postgres"]


def test_pinned_dockerfile_has_only_digest_pinned_bases():
    assert pin.check([LESSON / "Dockerfile.pinned"]) == []
    refs = pin.find_refs((LESSON / "Dockerfile.pinned").read_text())
    assert len(refs) == 2 and all(pin.parse_ref(r)["tag"] for r in refs), "keep the tag next to the digest"


def test_check_cli_exit_codes(tmp_path, capsys):
    f = tmp_path / "Dockerfile"
    f.write_text("FROM busybox:1.37.0\n")
    assert pin.main(["check", str(f)]) == 1
    f.write_text(f"FROM busybox:1.37.0@{D}\n")
    assert pin.main(["check", str(f)]) == 0
    assert "0 reference(s)" in capsys.readouterr().out
