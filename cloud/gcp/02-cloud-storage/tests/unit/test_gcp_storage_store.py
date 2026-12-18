"""Unit: store.py against an in-memory stand-in for Cloud Storage (no fake-gcs-server).

Author: Animesh Kumar Dubey

The stand-in keeps object generations the way Cloud Storage does: every write makes a
new generation, ``if_generation_match`` makes a write conditional (0 = create only, 412
otherwise), and an overwritten generation stays as a noncurrent version.
"""

import itertools
from types import SimpleNamespace

import google.auth
import pytest
from google.api_core import exceptions as gexc
from google.auth.credentials import AnonymousCredentials

from gcs_lesson.store import Conflict, client, create_only, ensure_bucket, replace_if, restore, versions

_gen = itertools.count(1000)


class FakeBlob:
    def __init__(self, bucket, name):
        self.bucket, self.name, self.generation = bucket, name, None

    def upload_from_string(self, data, content_type, if_generation_match):
        live = self.bucket.live(self.name)
        if if_generation_match != (live["generation"] if live else 0):
            raise gexc.PreconditionFailed(f"{self.name}: generation does not match")
        self.generation = self.bucket.write(self.name, data, content_type)


class FakeBucket:
    def __init__(self, name):
        self.name, self.versioning_enabled, self.objects = name, False, []

    def live(self, name):
        return next((o for o in reversed(self.objects) if o["name"] == name and o["time_deleted"] is None), None)

    def write(self, name, data, content_type):
        if (live := self.live(name)) is not None:
            live["time_deleted"] = "now"  # noncurrent, kept because versioning is on
        obj = {"name": name, "generation": next(_gen), "time_deleted": None, "data": data, "type": content_type}
        self.objects.append(obj)
        return obj["generation"]

    def blob(self, name):
        return FakeBlob(self, name)

    def copy_blob(self, src, dest_bucket, name, source_generation):
        old = next(o for o in self.objects if o["name"] == src.name and o["generation"] == source_generation)
        return SimpleNamespace(generation=dest_bucket.write(name, old["data"], old["type"]))


class FakeClient:
    def __init__(self):
        self.buckets, self.listed = {}, []

    def bucket(self, name):
        return FakeBucket(name)

    def create_bucket(self, b, location):
        if b.name in self.buckets:
            raise gexc.Conflict(f"{b.name} exists")
        b.location = location
        self.buckets[b.name] = b
        return b

    def get_bucket(self, name):
        return self.buckets[name]

    def list_blobs(self, bucket, prefix, versions):
        self.listed.append(versions)
        return [SimpleNamespace(name=o["name"], generation=o["generation"], time_deleted=o["time_deleted"],
                                size=len(o["data"])) for o in self.buckets[bucket].objects if o["name"].startswith(prefix)]


def test_client_for_the_emulator_and_for_cloud_storage(monkeypatch):
    fake = client("http://127.0.0.1:4443", "cdt-lessons")
    assert fake.project == "cdt-lessons" and fake._connection.API_BASE_URL == "http://127.0.0.1:4443"
    assert isinstance(fake._credentials, AnonymousCredentials)
    monkeypatch.setattr(google.auth, "default", lambda *a, **kw: (AnonymousCredentials(), "cdt-lessons"))
    real = client(None, "cdt-lessons")
    assert real.project == "cdt-lessons" and "googleapis.com" in real._connection.API_BASE_URL


def test_ensure_bucket_turns_versioning_on_and_is_idempotent():
    c = FakeClient()
    b = ensure_bucket(c, "exports")
    assert b.versioning_enabled and b.location == "EUROPE-WEST1"
    assert ensure_bucket(c, "exports") is b


def test_create_only_then_replace_if_unchanged():
    c = FakeClient()
    b = ensure_bucket(c, "exports")
    g1 = create_only(b, "exports/day.csv", b"v1")
    with pytest.raises(Conflict, match="exports/day.csv"):
        create_only(b, "exports/day.csv", b"again")
    g2 = replace_if(b, "exports/day.csv", b"v2", g1)
    assert g2 > g1
    with pytest.raises(Conflict, match=f"no longer generation {g1}"):
        replace_if(b, "exports/day.csv", b"v3", g1)  # a writer that read g1 lost the race
    assert b.live("exports/day.csv")["data"] == b"v2"


def test_versions_and_restore_keep_history():
    c = FakeClient()
    b = ensure_bucket(c, "exports")
    g1 = create_only(b, "exports/day.csv", b"good")
    g2 = replace_if(b, "exports/day.csv", b"broken", g1)
    create_only(b, "exports/day.csv.bak", b"other object with the same prefix")
    g3 = restore(b, "exports/day.csv", g1)
    assert b.live("exports/day.csv")["data"] == b"good"
    assert versions(c, "exports", "exports/day.csv") == [
        {"generation": g1, "live": False, "size": 4}, {"generation": g2, "live": False, "size": 6},
        {"generation": g3, "live": True, "size": 4}]
    assert c.listed == ["true"]  # the string, which fake-gcs-server understands
