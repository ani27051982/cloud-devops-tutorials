"""Integration: generations, versions and signed URLs against fake-gcs-server.

Author: Animesh Kumar Dubey

fake-gcs-server implements the JSON API (buckets, objects, generations, preconditions,
versioning with the memory backend) and path-style downloads. It does not check
signatures or apply lifecycle, IAM or public access settings; those are covered by
the unit tests.
"""

import threading
import urllib.request
import uuid
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from gcs_lesson.signed import sign_v4, verify_v4
from gcs_lesson.store import Conflict, client, create_only, ensure_bucket, replace_if, restore, versions

PROJECT = "cdt-lessons"


@pytest.fixture
def bucket(gcs_endpoint):
    c = client(gcs_endpoint, PROJECT)
    return c, ensure_bucket(c, f"exports-{uuid.uuid4().hex[:10]}")


def test_create_only_refuses_a_second_writer(bucket):
    _, b = bucket
    create_only(b, "exports/2026-12-17.csv", b"id,total\n1,10\n")
    with pytest.raises(Conflict):
        create_only(b, "exports/2026-12-17.csv", b"id,total\n")
    assert b.blob("exports/2026-12-17.csv").download_as_bytes() == b"id,total\n1,10\n"


def test_replace_if_unchanged_stops_the_stale_writer(bucket):
    _, b = bucket
    g1 = create_only(b, "exports/a.csv", b"v1")
    g2 = replace_if(b, "exports/a.csv", b"v2", g1)
    assert g2 > g1
    with pytest.raises(Conflict):
        replace_if(b, "exports/a.csv", b"v3 from a stale read", g1)
    assert b.blob("exports/a.csv").download_as_bytes() == b"v2"


def test_concurrent_creates_one_wins(bucket):
    _, b = bucket
    results = []

    def write(i):
        try:
            create_only(b, "exports/race.csv", f"writer {i}".encode())
            results.append("won")
        except Conflict:
            results.append("lost")

    threads = [threading.Thread(target=write, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["lost"] * 5 + ["won"]


def test_overwrite_and_delete_keep_noncurrent_versions(bucket):
    c, b = bucket
    g1 = create_only(b, "exports/b.csv", b"good")
    replace_if(b, "exports/b.csv", b"bad", g1)
    b.blob("exports/b.csv").delete()
    v = versions(c, b.name, "exports/b.csv")
    assert [x["live"] for x in v] == [False, False]
    assert not b.blob("exports/b.csv").exists()
    restore(b, "exports/b.csv", g1)
    assert b.blob("exports/b.csv").download_as_bytes() == b"good"
    assert [x["live"] for x in versions(c, b.name, "exports/b.csv")] == [False, False, True]


def test_signed_url_downloads_the_object(bucket, gcs_endpoint):
    _, b = bucket
    create_only(b, "exports/2026-12-17 orders.csv", b"id,total\n1,10\n")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    host = gcs_endpoint.split("://", 1)[1]
    now = datetime.now(timezone.utc)
    steps = sign_v4(method="GET", bucket=b.name, blob="exports/2026-12-17 orders.csv",
                    signer="exports-signer@cdt-lessons.iam.gserviceaccount.com", private_key=key,
                    when=now, expires_s=900, host=host, endpoint=gcs_endpoint)
    verify_v4(steps["url"], "GET", {}, key.public_key(), now)  # what Cloud Storage would check
    with urllib.request.urlopen(steps["url"], timeout=10) as r:
        assert r.read() == b"id,total\n1,10\n"


def test_bucket_is_versioned(bucket):
    c, b = bucket
    assert c.get_bucket(b.name).versioning_enabled is True
