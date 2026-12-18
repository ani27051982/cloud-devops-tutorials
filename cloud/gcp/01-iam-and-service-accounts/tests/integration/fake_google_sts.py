"""Local stand-ins for Google's Security Token Service and IAM Credentials API.

Author: Animesh Kumar Dubey

They follow the two calls google-auth's external_account credentials make:
  1. POST {token_url} (RFC 8693 token exchange): the GitHub OIDC token for a federated token.
     The fake checks the JWT's signature against a test issuer key, its issuer, audience and
     expiry, then the provider's attributeCondition (with the lesson's CEL evaluator), and
     maps attributes as attributeMapping says.
  2. POST .../serviceAccounts/{email}:generateAccessToken with the federated token:
     the fake asks the lesson's IAM model whether the federated principal may
     getAccessToken on that service account.
Every request is recorded so tests can assert what the SDK sent.
"""

from __future__ import annotations

import base64
import contextlib
import datetime
import http.server
import ipaddress
import json
import ssl
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

from gcpiam_lesson.access import decide
from gcpiam_lesson.cel import CelError, evaluate

ISSUER = "https://token.actions.githubusercontent.com"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Issuer:
    """Signs GitHub-shaped OIDC tokens with a throwaway RSA key."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def token(self, audience: str, *, repository: str, ref: str = "refs/heads/main", owner_id: str = "4711",
              lifetime: int = 300, key=None) -> str:
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": audience, "iat": now, "nbf": now, "exp": now + lifetime,
                  "sub": f"repo:{repository}:ref:{ref}", "repository": repository, "ref": ref,
                  "repository_owner": repository.split("/")[0], "repository_owner_id": owner_id}
        head = b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": "test"}).encode())
        body = b64(json.dumps(claims).encode())
        sig = (key or self.key).sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{head}.{body}.{b64(sig)}"

    def verify(self, jwt: str) -> dict:
        head, body, sig = jwt.split(".")
        self.key.public_key().verify(unb64(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return json.loads(unb64(body))

    def public_pem(self) -> bytes:
        return self.key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


class Google:
    """The fake services' state: the provider, the IAM policies and the request log."""

    def __init__(self, provider: dict, policies: dict, issuer: Issuer, pool_number: str = "123456789012"):
        self.provider, self.policies, self.issuer, self.pool_number = provider, policies, issuer, pool_number
        self.log: list[dict] = []

    def exchange(self, form: dict) -> tuple[int, dict]:
        audience = form.get("audience", "")
        if form.get("grant_type") != "urn:ietf:params:oauth:grant-type:token-exchange":
            return 400, {"error": "unsupported_grant_type"}
        if audience != "//iam.googleapis.com/" + self.provider["name"]:
            return 400, {"error": "invalid_target", "error_description": "unknown provider"}
        try:
            claims = self.issuer.verify(form["subject_token"])
        except Exception:  # noqa: BLE001 - any parse or signature failure
            return 400, {"error": "invalid_grant", "error_description": "token signature"}
        if claims["iss"] != self.provider["oidc"]["issuerUri"]:
            return 400, {"error": "invalid_grant", "error_description": "issuer"}
        if claims["aud"] != "https://iam.googleapis.com/" + self.provider["name"]:
            return 400, {"error": "invalid_grant", "error_description": "audience"}
        if claims["exp"] < time.time():
            return 400, {"error": "invalid_grant", "error_description": "expired"}
        cond = self.provider.get("attributeCondition")
        try:
            if cond and not evaluate(cond, {"assertion": claims}):
                return 400, {"error": "unauthorized_client", "error_description": "The given credential is rejected by the attribute condition."}
        except CelError as e:
            return 400, {"error": "invalid_request", "error_description": str(e)}
        attrs = {k.split(".", 1)[1]: claims[v.split(".", 1)[1]]
                 for k, v in self.provider["attributeMapping"].items() if k.startswith("attribute.")}
        pool = self.provider["name"].split("/providers/")[0]
        principal = f"principal://iam.googleapis.com/{pool}/subject/{claims['sub']}"
        federated = "fed." + b64(json.dumps({"principal": principal, "attributes": attrs}).encode())
        return 200, {"access_token": federated, "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
                     "token_type": "Bearer", "expires_in": 3600}

    def generate(self, email: str, bearer: str, body: dict) -> tuple[int, dict]:
        if not bearer.startswith("fed."):
            return 401, {"error": {"code": 401, "status": "UNAUTHENTICATED"}}
        who = json.loads(unb64(bearer[4:]))
        sa = f"projects/orders-prod/serviceAccounts/{email}"
        verdict = decide(self.policies, {"principal": who["principal"], "attributes": who["attributes"],
                                         "permission": "iam.serviceAccounts.getAccessToken",
                                         "resource": {"name": sa, "type": "iam.googleapis.com/ServiceAccount"},
                                         "within": ["projects/orders-prod", sa]})
        if verdict["decision"] != "ALLOW":
            return 403, {"error": {"code": 403, "status": "PERMISSION_DENIED",
                                   "message": f"Permission 'iam.serviceAccounts.getAccessToken' denied on {email}"}}
        expire = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
        return 200, {"accessToken": f"ya29.fake-for-{email}", "expireTime": expire}


def self_signed(folder: Path) -> tuple[Path, Path]:
    """A throwaway certificate for 127.0.0.1 (google-auth only calls IAM over https)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = folder / "fake-google.pem", folder / "fake-google.key"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_path, key_path


@contextlib.contextmanager
def serve(google: Google):
    """Yield (base URL, CA file) of one https server answering both APIs."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802 - http.server API
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            ctype = self.headers.get("Content-Type", "")
            body = dict(urllib.parse.parse_qsl(raw)) if "form" in ctype else (json.loads(raw) if raw else {})
            entry = {"path": self.path, "body": body, "authorization": self.headers.get("Authorization", "")}
            google.log.append(entry)
            if self.path == "/v1/token":
                status, out = google.exchange(body)
            elif self.path.endswith(":generateAccessToken"):
                email = urllib.parse.unquote(self.path.split("/serviceAccounts/")[1].split(":")[0])
                status, out = google.generate(email, entry["authorization"].removeprefix("Bearer "), body)
            else:
                status, out = 404, {"error": "not found"}
            data = json.dumps(out).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with tempfile.TemporaryDirectory() as tmp:
        cert, key = self_signed(Path(tmp))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"https://127.0.0.1:{server.server_address[1]}", str(cert)
        finally:
            server.shutdown()
            server.server_close()
