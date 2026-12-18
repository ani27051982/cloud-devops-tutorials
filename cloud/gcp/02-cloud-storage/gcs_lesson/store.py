"""Writing exports safely with object generations: create-only, replace-if-unchanged, restore.

Author: Animesh Kumar Dubey

Every write of an object makes a new generation number. Preconditions on it turn
"upload" into compare-and-swap: if_generation_match=0 creates only when nothing is
there; if_generation_match=<n> replaces only the version the writer read. With
versioning on, an overwritten or deleted generation stays as a noncurrent version and
can be copied back.
"""

from __future__ import annotations

from google.api_core import exceptions as gexc
from google.auth.credentials import AnonymousCredentials
from google.cloud import storage


class Conflict(Exception):
    """Someone else wrote the object first (HTTP 412)."""


def client(endpoint: str | None, project: str) -> storage.Client:
    """A client for fake-gcs-server (endpoint given) or for Cloud Storage (application default credentials)."""
    if endpoint:
        return storage.Client(project, credentials=AnonymousCredentials(), client_options={"api_endpoint": endpoint})
    return storage.Client(project)


def ensure_bucket(c: storage.Client, name: str, location: str = "EUROPE-WEST1") -> storage.Bucket:
    b = c.bucket(name)
    b.versioning_enabled = True
    try:
        return c.create_bucket(b, location=location)
    except gexc.Conflict:
        return c.get_bucket(name)


def create_only(bucket: storage.Bucket, name: str, data: bytes, content_type: str = "text/csv") -> int:
    """Write a new export; Conflict if the name is taken. Returns the generation."""
    blob = bucket.blob(name)
    try:
        blob.upload_from_string(data, content_type=content_type, if_generation_match=0)
    except gexc.PreconditionFailed as e:
        raise Conflict(name) from e
    return blob.generation


def replace_if(bucket: storage.Bucket, name: str, data: bytes, generation: int, content_type: str = "text/csv") -> int:
    """Overwrite only the generation the caller read; Conflict otherwise."""
    blob = bucket.blob(name)
    try:
        blob.upload_from_string(data, content_type=content_type, if_generation_match=generation)
    except gexc.PreconditionFailed as e:
        raise Conflict(f"{name} is no longer generation {generation}") from e
    return blob.generation


def versions(c: storage.Client, bucket: str, name: str) -> list[dict]:
    """All generations of one object, oldest first."""
    # "true" as a string: the client would send versions=True, which fake-gcs-server reads as false
    blobs = c.list_blobs(bucket, prefix=name, versions="true")  # type: ignore[arg-type]
    out = [{"generation": b.generation, "live": b.time_deleted is None, "size": b.size} for b in blobs if b.name == name]
    return sorted(out, key=lambda v: v["generation"])


def restore(bucket: storage.Bucket, name: str, generation: int) -> int:
    """Copy an old generation back on top; the bad version becomes noncurrent, not lost."""
    src = bucket.blob(name)
    new = bucket.copy_blob(src, bucket, name, source_generation=generation)
    return new.generation
