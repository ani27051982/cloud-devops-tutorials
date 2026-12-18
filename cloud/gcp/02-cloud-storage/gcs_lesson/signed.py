"""V4 signed URLs for Cloud Storage, built step by step, and the check the server makes.

Author: Animesh Kumar Dubey

A signed URL is a canonical request (method, path, query, headers) hashed into a
string-to-sign, signed with the service account's RSA key (GOOG4-RSA-SHA256). Signing is
offline: no API call, only the private key. The server rebuilds the same canonical
request and checks the signature with the account's public key and the expiry.
In production the key stays in Google (iamcredentials signBlob or an attached service
account); the tests here use a throwaway key generated at run time.
"""

from __future__ import annotations

import binascii
import hashlib
import urllib.parse
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

ALGORITHM = "GOOG4-RSA-SHA256"
MAX_EXPIRY = 7 * 24 * 3600  # the V4 limit
LESSON_MAX_EXPIRY = 15 * 60  # the lesson's own limit for export downloads
UNSIGNED = "UNSIGNED-PAYLOAD"


class SignedUrlError(ValueError):
    pass


def _q(text: str, safe: str = "") -> str:
    return urllib.parse.quote(text, safe=safe)


def canonical(method: str, path: str, query: dict[str, str], headers: dict[str, str]) -> tuple[str, str]:
    """(canonical request, signed header names)."""
    hdrs = {k.lower(): " ".join(v.split()) for k, v in headers.items()}
    names = ";".join(sorted(hdrs))
    q = "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(query.items()))
    lines = [method, _q(path, safe="/~"), q, "".join(f"{k}:{hdrs[k]}\n" for k in sorted(hdrs)), names, UNSIGNED]
    return "\n".join(lines), names


def string_to_sign(stamp: str, scope: str, canonical_request: str) -> str:
    return "\n".join([ALGORITHM, stamp, scope, hashlib.sha256(canonical_request.encode()).hexdigest()])


def sign_v4(*, method: str, bucket: str, blob: str, signer: str, private_key, when: datetime, expires_s: int,
            host: str = "storage.googleapis.com", headers: dict[str, str] | None = None,
            endpoint: str | None = None) -> dict:
    """Build a path-style V4 URL. Returns the URL and its intermediate steps."""
    if not 1 <= expires_s <= MAX_EXPIRY:
        raise SignedUrlError(f"expiry must be 1..{MAX_EXPIRY} s")
    stamp = when.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    scope = f"{stamp[:8]}/auto/storage/goog4_request"
    hdrs = {"host": host} | {k.lower(): v for k, v in (headers or {}).items()}
    names = ";".join(sorted(hdrs))
    query = {"X-Goog-Algorithm": ALGORITHM, "X-Goog-Credential": f"{signer}/{scope}", "X-Goog-Date": stamp,
             "X-Goog-Expires": str(expires_s), "X-Goog-SignedHeaders": names}
    path = f"/{bucket}/{blob}"
    creq, _ = canonical(method, path, query, hdrs)
    sts = string_to_sign(stamp, scope, creq)
    sig = binascii.hexlify(private_key.sign(sts.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()
    base = endpoint or f"https://{host}"
    url = f"{base}{_q(path, safe='/~')}?" + "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(query.items())) + f"&X-Goog-Signature={sig}"
    return {"url": url, "canonical_request": creq, "string_to_sign": sts, "signature": sig}


def verify_v4(url: str, method: str, headers: dict[str, str], public_key, now: datetime, host: str | None = None) -> None:
    """What the server does: rebuild, check the signature and the time window. Raises SignedUrlError."""
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    sig = query.pop("X-Goog-Signature", None)
    if not sig or query.get("X-Goog-Algorithm") != ALGORITHM:
        raise SignedUrlError("not a V4 signed URL")
    stamp = query["X-Goog-Date"]
    signed_at = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if now < signed_at - timedelta(minutes=5):
        raise SignedUrlError("signed in the future")
    if now > signed_at + timedelta(seconds=int(query["X-Goog-Expires"])):
        raise SignedUrlError("expired")
    names = query["X-Goog-SignedHeaders"].split(";")
    given = {k.lower(): v for k, v in headers.items()} | {"host": host or parts.netloc}
    if any(n not in given for n in names):
        raise SignedUrlError("a signed header is missing from the request")
    creq, _ = canonical(method, urllib.parse.unquote(parts.path), query, {n: given[n] for n in names})
    scope = query["X-Goog-Credential"].split("/", 1)[1]
    try:
        public_key.verify(binascii.unhexlify(sig), string_to_sign(stamp, scope, creq).encode(),
                          padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, binascii.Error) as e:
        raise SignedUrlError("signature does not match") from e


def describe(url: str) -> dict:
    """The parts of a signed URL a reviewer looks at (no signature)."""
    parts = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(parts.query))
    return {"path": parts.path, "signer": q["X-Goog-Credential"].split("/")[0], "date": q["X-Goog-Date"],
            "expires_s": int(q["X-Goog-Expires"]), "signed_headers": q["X-Goog-SignedHeaders"].split(";")}
