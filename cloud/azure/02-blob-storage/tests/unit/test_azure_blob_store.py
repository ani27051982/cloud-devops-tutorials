"""Unit tests: store.py against an in-memory stand-in for the Blob service (no Azurite).

Author: Animesh Kumar Dubey

The stand-in keeps the parts of Blob storage that store.py relies on: an etag that
changes on every write, conditional writes (412 -> ResourceModifiedError), exclusive
leases, snapshots and copies from a snapshot URL. The Azurite integration tests run the
same functions against the real service API.
"""

import itertools
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from azure.core import MatchConditions
from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceModifiedError

from blob_lesson.store import (Conflict, ensure_container, leased, manifest, put_export, restore_snapshot,
                               snapshot_then_overwrite, update_if_unchanged)

_etags = itertools.count(1)


class FakeBlob:
    def __init__(self, container, name, snapshot=None):
        self.container, self.name, self.snapshot = container, name, snapshot

    @property
    def url(self):
        suffix = f"?snapshot={self.snapshot}" if self.snapshot else ""
        return f"https://acct.blob.core.windows.net/{self.container.name}/{self.name}{suffix}"

    def upload_blob(self, data, overwrite=False, etag=None, match_condition=None, standard_blob_tier=None,
                    metadata=None, content_settings=None):
        cur = self.container.blobs.get(self.name)
        if cur and cur["lease"]:
            raise HttpResponseError(message="LeaseIdMissing")
        if match_condition == MatchConditions.IfNotModified and (not cur or cur["etag"] != etag):
            raise ResourceModifiedError(message="ConditionNotMet")
        blob = {"data": bytes(data), "etag": f'"0x{next(_etags)}"', "metadata": metadata or {},
                "tier": standard_blob_tier.value if standard_blob_tier else "Hot", "lease": None,
                "snapshots": cur["snapshots"] if cur else {}, "settings": content_settings}
        self.container.blobs[self.name] = blob
        return {"etag": blob["etag"], "last_modified": "now"}

    def acquire_lease(self, lease_duration):
        blob = self.container.blobs[self.name]
        if blob["lease"]:
            taken = HttpResponseError(message="There is already a lease present.")
            taken.error_code = "LeaseAlreadyPresent"  # the SDK sets it from the x-ms-error-code header
            raise taken
        blob["lease"] = lease_duration
        return SimpleNamespace(release=lambda: blob.update(lease=None))

    def create_snapshot(self):
        blob = self.container.blobs[self.name]
        sid = f"2026-12-18T09:00:0{len(blob['snapshots'])}Z"
        blob["snapshots"][sid] = blob["data"]
        return {"snapshot": sid}

    def start_copy_from_url(self, url):
        if self.container.copy_status != "success":
            return {"copy_status": self.container.copy_status}
        sid = parse_qs(urlsplit(url).query)["snapshot"][0]
        blob = self.container.blobs[self.name]
        blob["data"], blob["etag"] = blob["snapshots"][sid], f'"0x{next(_etags)}"'
        return {"copy_status": "success"}

    def read(self):
        return self.container.blobs[self.name]["data"]


class FakeContainer:
    def __init__(self, name):
        self.name, self.blobs, self.created, self.copy_status = name, {}, False, "success"

    def create_container(self):
        if self.created:
            raise ResourceExistsError(message="ContainerAlreadyExists")
        self.created = True

    def get_blob_client(self, name, snapshot=None):
        return FakeBlob(self, name, snapshot)

    def list_blobs(self, name_starts_with="", include=None):
        assert include == ["metadata"]
        return [SimpleNamespace(name=n, size=len(b["data"]), blob_tier=b["tier"], metadata=b["metadata"])
                for n, b in sorted(self.blobs.items()) if n.startswith(name_starts_with)]


class FakeService:
    def __init__(self):
        self.containers = {}

    def get_container_client(self, name):
        return self.containers.setdefault(name, FakeContainer(name))


@pytest.fixture
def container():
    return ensure_container(FakeService(), "exports")


def test_ensure_container_is_idempotent():
    svc = FakeService()
    first = ensure_container(svc, "exports")
    assert ensure_container(svc, "exports") is first and first.created


def test_put_export_writes_metadata_tier_and_cache_headers(container):
    put = put_export(container, "exports/2026-12-17.csv", b"id\n1\n", day="2026-12-17", rows=1, tier="Cool")
    put_export(container, "exports/2026-12-18.csv", b"id\n", day="2026-12-18", rows=0)
    put_export(container, "tmp/x.csv", b"", day="2026-12-18", rows=0)
    assert put["etag"].startswith('"0x')
    blob = container.blobs["exports/2026-12-17.csv"]
    assert blob["settings"].content_type == "text/csv" and blob["settings"].cache_control == "private, max-age=300"
    assert manifest(container) == [
        {"name": "exports/2026-12-17.csv", "size": 5, "tier": "Cool", "metadata": {"day": "2026-12-17", "rows": "1"}},
        {"name": "exports/2026-12-18.csv", "size": 3, "tier": "Hot", "metadata": {"day": "2026-12-18", "rows": "0"}}]


def test_update_if_unchanged_is_optimistic_concurrency(container):
    etag = put_export(container, "exports/a.csv", b"v1", day="d", rows=1)["etag"]
    new = update_if_unchanged(container, "exports/a.csv", b"v2", etag)
    assert new != etag and container.blobs["exports/a.csv"]["data"] == b"v2"
    with pytest.raises(Conflict, match="changed since etag"):
        update_if_unchanged(container, "exports/a.csv", b"v3", etag)  # a second writer with the old etag
    assert container.blobs["exports/a.csv"]["data"] == b"v2"


def test_a_lease_makes_one_writer_exclusive_and_is_released(container):
    put_export(container, "exports/a.csv", b"v1", day="d", rows=1)
    with leased(container, "exports/a.csv", seconds=20) as (bc, lease):
        assert container.blobs["exports/a.csv"]["lease"] == 20
        with pytest.raises(Conflict, match="leased by someone else"):
            with leased(container, "exports/a.csv"):
                pass
    assert container.blobs["exports/a.csv"]["lease"] is None
    with pytest.raises(RuntimeError):
        with leased(container, "exports/a.csv"):
            raise RuntimeError("the writer crashed")
    assert container.blobs["exports/a.csv"]["lease"] is None  # released on the way out


def test_snapshot_then_restore(container):
    put_export(container, "exports/a.csv", b"good", day="d", rows=1)
    snap = snapshot_then_overwrite(container, "exports/a.csv", b"broken")
    assert container.blobs["exports/a.csv"]["data"] == b"broken"
    restore_snapshot(container, "exports/a.csv", snap)
    assert container.blobs["exports/a.csv"]["data"] == b"good"


def test_restore_refuses_an_unfinished_copy(container):
    put_export(container, "exports/a.csv", b"good", day="d", rows=1)
    snap = snapshot_then_overwrite(container, "exports/a.csv", b"broken")
    container.copy_status = "pending"
    with pytest.raises(RuntimeError, match="is pending"):
        restore_snapshot(container, "exports/a.csv", snap)
