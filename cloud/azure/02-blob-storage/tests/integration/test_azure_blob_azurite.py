"""Integration: order exports in Azurite with the real azure-storage-blob SDK.

Author: Animesh Kumar Dubey

Azurite serves plain http, so SAS tokens here are signed for ``https,http``; the first
test shows Azurite refusing an https-only SAS over http, as Azure would.
"""

import datetime as dt
import uuid

import pytest
import requests
from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

import cloudkit
from blob_lesson.sas import read_sas, upload_sas
from blob_lesson.store import (Conflict, ensure_container, leased, manifest, put_export, restore_snapshot,
                               snapshot_then_overwrite, update_if_unchanged)

ACC = cloudkit.AZURITE_ACCOUNT, cloudkit.AZURITE_KEY
CSV = b"orderId,item,quantity\n1,book,2\n"


@pytest.fixture
def container(azurite_blob_endpoint):
    svc = BlobServiceClient.from_connection_string(cloudkit.azurite_connection_string(azurite_blob_endpoint))
    c = ensure_container(svc, f"exports-{uuid.uuid4().hex[:8]}")
    yield c, azurite_blob_endpoint
    c.delete_container()


def now():
    return dt.datetime.now(dt.timezone.utc)


def test_container_is_private_and_exports_carry_metadata(container):
    c, endpoint = container
    put_export(c, "exports/2026-12-17.csv", CSV, day="2026-12-17", rows=1)
    assert c.get_container_properties().public_access is None
    assert requests.get(f"{endpoint}/{c.container_name}/exports/2026-12-17.csv", timeout=10).status_code in (401, 403, 404)
    props = c.get_blob_client("exports/2026-12-17.csv").get_blob_properties()
    assert props.metadata == {"day": "2026-12-17", "rows": "1"}
    assert props.content_settings.content_type == "text/csv"
    assert manifest(c)[0]["name"] == "exports/2026-12-17.csv"


def test_read_sas_reads_and_nothing_else(container):
    c, endpoint = container
    put_export(c, "exports/a.csv", CSV, day="2026-12-17", rows=1)
    url = f"{endpoint}/{c.container_name}/exports/a.csv"
    https_only = read_sas(*ACC, c.container_name, "exports/a.csv", now())
    assert requests.get(f"{url}?{https_only}", timeout=10).status_code == 403  # spr=https over http
    token = read_sas(*ACC, c.container_name, "exports/a.csv", now(), protocol="https,http")
    assert requests.get(f"{url}?{token}", timeout=10).content == CSV
    put = requests.put(f"{url}?{token}", data=b"x", headers={"x-ms-blob-type": "BlockBlob"}, timeout=10)
    assert put.status_code == 403
    other = f"{endpoint}/{c.container_name}/exports/b.csv?{token}"
    assert requests.get(other, timeout=10).status_code == 403  # the signature names one blob


def test_an_expired_sas_is_refused(container):
    c, endpoint = container
    put_export(c, "exports/a.csv", CSV, day="2026-12-17", rows=1)
    token = read_sas(*ACC, c.container_name, "exports/a.csv", now() - dt.timedelta(minutes=30),
                     minutes=10, protocol="https,http")
    assert requests.get(f"{endpoint}/{c.container_name}/exports/a.csv?{token}", timeout=10).status_code == 403


def test_upload_sas_lets_a_client_upload_one_file(container):
    c, endpoint = container
    token = upload_sas(*ACC, c.container_name, "uploads/u-1.csv", now(), protocol="https,http")
    r = requests.put(f"{endpoint}/{c.container_name}/uploads/u-1.csv?{token}", data=CSV,
                     headers={"x-ms-blob-type": "BlockBlob"}, timeout=10)
    assert r.status_code == 201
    again = requests.put(f"{endpoint}/{c.container_name}/uploads/u-1.csv?{token}", data=b"replaced",
                         headers={"x-ms-blob-type": "BlockBlob"}, timeout=10)
    assert again.status_code == 403  # create, not write: the link works once
    assert c.get_blob_client("uploads/u-1.csv").download_blob().readall() == CSV
    assert requests.get(f"{endpoint}/{c.container_name}/uploads/u-1.csv?{token}", timeout=10).status_code == 403


def test_etag_stops_a_lost_update(container):
    c, _ = container
    etag = put_export(c, "exports/a.csv", CSV, day="2026-12-17", rows=1)["etag"]
    update_if_unchanged(c, "exports/a.csv", CSV + b"2,pen,1\n", etag)  # first writer wins
    with pytest.raises(Conflict):
        update_if_unchanged(c, "exports/a.csv", b"stale", etag)
    assert c.get_blob_client("exports/a.csv").download_blob().readall().endswith(b"2,pen,1\n")


def test_a_lease_makes_one_writer_exclusive(container):
    c, _ = container
    put_export(c, "exports/a.csv", CSV, day="2026-12-17", rows=1)
    with leased(c, "exports/a.csv", seconds=15) as (bc, lease):
        with pytest.raises(HttpResponseError) as e:
            c.get_blob_client("exports/a.csv").upload_blob(b"no lease", overwrite=True)
        assert e.value.status_code == 412
        bc.upload_blob(b"with the lease", overwrite=True, lease=lease)
        with pytest.raises(Conflict):
            with leased(c, "exports/a.csv"):
                pass
    c.get_blob_client("exports/a.csv").upload_blob(b"after release", overwrite=True)


def test_only_a_held_lease_is_reported_as_a_conflict(container):
    c, _ = container
    with pytest.raises(ResourceNotFoundError):  # nobody holds a lease on a blob that does not exist
        with leased(c, "exports/missing.csv"):
            pass


def test_snapshot_restores_an_overwritten_export(container):
    c, _ = container
    put_export(c, "exports/a.csv", CSV, day="2026-12-17", rows=1)
    snap = snapshot_then_overwrite(c, "exports/a.csv", b"broken export")
    restore_snapshot(c, "exports/a.csv", snap)
    assert c.get_blob_client("exports/a.csv").download_blob().readall() == CSV


def test_archive_tier_is_offline_until_rehydrated(container):
    c, _ = container
    put_export(c, "exports/old.csv", CSV, day="2026-01-01", rows=1, tier="Cool")
    bc = c.get_blob_client("exports/old.csv")
    assert bc.get_blob_properties().blob_tier == "Cool"
    bc.set_standard_blob_tier("Archive")
    with pytest.raises(HttpResponseError) as e:
        bc.download_blob().readall()
    assert e.value.error_code == "BlobArchived"
    bc.set_standard_blob_tier("Hot", rehydrate_priority="Standard")  # Azure: up to 15 hours; Azurite: at once
    assert bc.download_blob().readall() == CSV


def test_upload_without_overwrite_creates_only_once(container):
    """overwrite=False sends If-None-Match: *, so a second writer cannot replace a finished export."""
    c, _ = container
    bc = c.get_blob_client("exports/once.csv")
    bc.upload_blob(CSV)
    with pytest.raises(ResourceExistsError):
        bc.upload_blob(b"again")
    assert bc.download_blob().readall() == CSV
