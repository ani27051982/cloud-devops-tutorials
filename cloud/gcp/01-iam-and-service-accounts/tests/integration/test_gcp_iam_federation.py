"""Integration: google-auth's workload identity federation flow against local STS and IAM Credentials.

Author: Animesh Kumar Dubey

The real SDK path runs (identity_pool.Credentials reading a token file, the RFC 8693
exchange, then impersonation); only the two Google endpoints are local fakes that apply
the lesson's provider and IAM policies.
"""

import json

import google.auth.exceptions
import google.auth.transport.requests
import pytest
import requests
from google.auth import identity_pool

from fake_google_sts import Google, Issuer, serve
from gcpiam_lesson import load

AUD = "https://iam.googleapis.com/" + load("wif", "github-provider")["name"]
SCOPE = "https://www.googleapis.com/auth/cloud-platform"


@pytest.fixture(scope="module")
def issuer():
    return Issuer()


def run(issuer, tmp_path, token, provider="github-provider", policies="orders-prod"):
    fake = Google(load("wif", provider), load("policies", policies), issuer)
    with serve(fake) as (url, ca):
        info = {k: v for k, v in load("wif", "credential-config").items() if not k.startswith("_")}
        info["token_url"] = url + "/v1/token"
        info["service_account_impersonation_url"] = info["service_account_impersonation_url"].replace(
            "https://iamcredentials.googleapis.com", url)
        path = tmp_path / "oidc-token.jwt"
        path.write_text(token)
        info["credential_source"] = {"file": str(path), "format": {"type": "text"}}
        creds = identity_pool.Credentials.from_info(info, scopes=[SCOPE])
        try:
            session = requests.Session()
            session.trust_env = False  # no proxy for 127.0.0.1, and no CA bundle from the environment
            session.verify = ca  # TLS stays verified, against the fake's own certificate
            creds.refresh(google.auth.transport.requests.Request(session))
            return creds.token, fake.log, None
        except (google.auth.exceptions.RefreshError, google.auth.exceptions.OAuthError) as e:
            return None, fake.log, str(e)


def test_main_branch_of_the_repository_gets_a_deployer_token(issuer, tmp_path):
    token, log, err = run(issuer, tmp_path, issuer.token(AUD, repository="acme/orders"))
    assert err is None and token == "ya29.fake-for-orders-deployer@orders-prod.iam.gserviceaccount.com"
    sts, iam = log
    assert sts["path"] == "/v1/token"
    assert sts["body"]["subject_token_type"] == "urn:ietf:params:oauth:token-type:jwt"
    assert sts["body"]["audience"].startswith("//iam.googleapis.com/projects/123456789012/")
    assert iam["authorization"].startswith("Bearer fed.") and iam["body"]["scope"] == [SCOPE]


def test_another_repository_passes_sts_but_cannot_impersonate(issuer, tmp_path):
    token, log, err = run(issuer, tmp_path, issuer.token(AUD, repository="acme/website"))
    assert token is None and "PERMISSION_DENIED" in err
    assert [e["path"] for e in log][0] == "/v1/token" and len(log) == 2


@pytest.mark.parametrize("claims,why", [
    ({"repository": "mallory/orders", "owner_id": "666"}, "attribute condition"),
    ({"repository": "acme/orders", "ref": "refs/heads/feature-x"}, "attribute condition"),
    ({"repository": "acme/orders", "lifetime": -60}, "expired"),
])
def test_sts_rejects(issuer, tmp_path, claims, why):
    token, log, err = run(issuer, tmp_path, issuer.token(AUD, **claims))
    assert token is None and why in err and len(log) == 1


def test_token_signed_by_another_key_is_rejected(issuer, tmp_path):
    other = Issuer()
    token, _, err = run(issuer, tmp_path, issuer.token(AUD, repository="acme/orders", key=other.key))
    assert token is None and "signature" in err


def test_token_for_another_audience_is_rejected(issuer, tmp_path):
    token, _, err = run(issuer, tmp_path, issuer.token("https://iam.googleapis.com/projects/1/x", repository="acme/orders"))
    assert token is None and "audience" in err


def test_first_draft_lets_any_repository_deploy(issuer, tmp_path):
    """No attribute condition and the whole pool bound: a stranger's workflow gets the token."""
    token, _, err = run(issuer, tmp_path, issuer.token(AUD, repository="mallory/orders", owner_id="666"),
                        provider="first-draft-provider", policies="first-draft")
    assert err is None and token.startswith("ya29.")


def test_credential_config_holds_no_secret():
    text = json.dumps(load("wif", "credential-config"))
    assert "private_key" not in text and "client_secret" not in text
