"""Shared access signatures for order exports: short, narrow, and https only.

Author: Animesh Kumar Dubey

A SAS is a URL that carries its own authorization: anyone holding it can use it until
it expires. So every SAS here:

* is for one blob (never the container or the account);
* allows one operation: read a finished export, or create one upload (``c`` without ``w``:
  the link cannot overwrite what is there, not even its own upload);
* starts 5 minutes in the past (clock skew between client and service) and lasts at most
  60 minutes;
* is https only (``spr=https``), so it is never sent in the clear;
* can be pinned to a client IP range.

Signed with the account key here, because Azurite has one. In Azure, with shared keys
disabled, sign with a **user delegation key** instead: ``get_user_delegation_key`` with the
app's managed identity, passed to ``generate_blob_sas`` as ``user_delegation_key``. Revoking
the account's user delegation keys ends every SAS signed with one.
"""

from __future__ import annotations

import datetime as dt
from urllib.parse import parse_qs

from azure.storage.blob import BlobSasPermissions, generate_blob_sas

MAX_MINUTES = 60
SKEW = dt.timedelta(minutes=5)


def _window(now: dt.datetime, minutes: int) -> tuple[dt.datetime, dt.datetime]:
    if not 1 <= minutes <= MAX_MINUTES:
        raise ValueError(f"a SAS lasts 1 to {MAX_MINUTES} minutes, not {minutes}")
    return now - SKEW, now + dt.timedelta(minutes=minutes)


def read_sas(account: str, key: str, container: str, blob: str, now: dt.datetime, minutes: int = 15,
             ip: str | None = None, protocol: str = "https") -> str:
    """Read one export."""
    start, expiry = _window(now, minutes)
    return generate_blob_sas(account, container, blob, account_key=key, permission=BlobSasPermissions(read=True),
                             start=start, expiry=expiry, ip=ip, protocol=protocol)


def upload_sas(account: str, key: str, container: str, blob: str, now: dt.datetime, minutes: int = 10,
               protocol: str = "https") -> str:
    """Create one new blob under uploads/: create only, no read, no overwrite of other blobs."""
    if not blob.startswith("uploads/"):
        raise ValueError("upload SAS only for blobs under uploads/")
    start, expiry = _window(now, minutes)
    return generate_blob_sas(account, container, blob, account_key=key,
                             permission=BlobSasPermissions(create=True),
                             start=start, expiry=expiry, protocol=protocol)


def describe(token: str) -> dict:
    """The fields of a SAS token, without its signature."""
    q = {k: v[0] for k, v in parse_qs(token).items()}
    q.pop("sig", None)
    return q
