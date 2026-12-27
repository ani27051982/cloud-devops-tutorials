"""Order exports in a container: write, read with etags, leases, tiers and snapshots.

Author: Animesh Kumar Dubey
"""

from __future__ import annotations

import contextlib

from azure.core import MatchConditions
from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceModifiedError
from azure.storage.blob import ContainerClient, ContentSettings, StandardBlobTier


class Conflict(Exception):
    """Someone else changed the blob (etag) or holds its lease."""


def ensure_container(svc, name: str) -> ContainerClient:
    """A private container (no anonymous access)."""
    c = svc.get_container_client(name)
    try:
        c.create_container()
    except ResourceExistsError:
        pass
    return c


def put_export(c: ContainerClient, name: str, data: bytes, day: str, rows: int, tier: str | None = None) -> dict:
    """Write an export with metadata the lifecycle and readers can use; returns its etag."""
    bc = c.get_blob_client(name)
    r = bc.upload_blob(data, overwrite=True, standard_blob_tier=StandardBlobTier(tier) if tier else None, metadata={"day": day, "rows": str(rows)},
                       content_settings=ContentSettings(content_type="text/csv", cache_control="private, max-age=300"))
    return {"etag": r["etag"], "last_modified": r["last_modified"]}


def update_if_unchanged(c: ContainerClient, name: str, data: bytes, etag: str) -> str:
    """Optimistic concurrency: overwrite only if the blob still has the etag we read."""
    try:
        r = c.get_blob_client(name).upload_blob(data, overwrite=True, etag=etag,
                                                match_condition=MatchConditions.IfNotModified)
    except ResourceModifiedError as e:
        raise Conflict(f"{name} changed since etag {etag}") from e
    return r["etag"]


@contextlib.contextmanager
def leased(c: ContainerClient, name: str, seconds: int = 15):
    """An exclusive writer: other writes fail with 412 until the lease ends or is released."""
    bc = c.get_blob_client(name)
    try:
        lease = bc.acquire_lease(lease_duration=seconds)
    except HttpResponseError as e:
        if getattr(e, "error_code", None) != "LeaseAlreadyPresent":
            raise  # a missing blob or an unreachable service is not another writer
        raise Conflict(f"{name} is leased by someone else") from e
    try:
        yield bc, lease
    finally:
        lease.release()


def snapshot_then_overwrite(c: ContainerClient, name: str, data: bytes) -> str:
    """Keep a point-in-time copy before replacing; returns the snapshot id."""
    bc = c.get_blob_client(name)
    snap = bc.create_snapshot()["snapshot"]
    bc.upload_blob(data, overwrite=True)
    return snap


def restore_snapshot(c: ContainerClient, name: str, snapshot: str) -> None:
    bc = c.get_blob_client(name)
    copy = bc.start_copy_from_url(c.get_blob_client(name, snapshot=snapshot).url)  # same account: completes at once
    if copy["copy_status"] != "success":
        raise RuntimeError(f"copy of {name}@{snapshot} is {copy['copy_status']}")


def manifest(c: ContainerClient, prefix: str = "exports/") -> list[dict]:
    """What a reader sees: name, size, tier and metadata of each export."""
    return [{"name": b.name, "size": b.size, "tier": b.blob_tier, "metadata": b.metadata}
            for b in c.list_blobs(name_starts_with=prefix, include=["metadata"])]

