"""Integration: the real azure-identity code against a local identity endpoint, and the
local fallback against Azurite.

Author: Animesh Kumar Dubey
"""

import pytest
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import DefaultAzureCredential

import cloudkit
from fake_identity_endpoint import HEADER_VALUE, identity_endpoint
from msi_lesson.credential import blob_service, chain_names, credential

STORAGE = "https://storage.azure.com/.default"
NO_DEV_TOOLS = dict(exclude_cli_credential=True, exclude_powershell_credential=True,
                    exclude_developer_cli_credential=True, exclude_visual_studio_code_credential=True,
                    exclude_shared_token_cache_credential=True)


@pytest.fixture
def app_service_env(monkeypatch):
    for var in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_CLIENT_SECRET", "AZURE_FEDERATED_TOKEN_FILE", "MSI_ENDPOINT"):
        monkeypatch.delenv(var, raising=False)

    def use(url):
        monkeypatch.setenv("IDENTITY_ENDPOINT", url)
        monkeypatch.setenv("IDENTITY_HEADER", HEADER_VALUE)
    return use


def test_default_credential_falls_through_to_the_managed_identity(app_service_env):
    with identity_endpoint() as (url, calls):
        app_service_env(url)
        cred = DefaultAzureCredential(**NO_DEV_TOOLS)
        token = cred.get_token(STORAGE)
        assert token.token == "fake.system-assigned.https://storage.azure.com"
        assert calls[0]["header"] == HEADER_VALUE and calls[0]["query"]["api-version"] == "2019-08-01"
        assert chain_names(cred)[:3] == ["EnvironmentCredential", "WorkloadIdentityCredential", "ManagedIdentityCredential"]


def test_tokens_are_cached_until_near_expiry(app_service_env):
    with identity_endpoint() as (url, calls):
        app_service_env(url)
        cred = credential()
        first, second = cred.get_token(STORAGE), cred.get_token(STORAGE)
        assert first.token == second.token and len(calls) == 1
        cred.get_token("https://vault.azure.net/.default")  # another audience is another token
        assert len(calls) == 2


def test_user_assigned_identity_is_chosen_by_client_id(app_service_env, monkeypatch):
    client_id = "11111111-2222-3333-4444-555555555555"
    with identity_endpoint() as (url, calls):
        app_service_env(url)
        monkeypatch.setenv("AZURE_CLIENT_ID", client_id)
        assert credential().get_token(STORAGE).token.startswith(f"fake.{client_id}.")
        assert calls[0]["query"]["client_id"] == client_id


def test_an_identity_that_is_not_assigned_fails_loudly(app_service_env):
    with identity_endpoint(status=400) as (url, _):
        app_service_env(url)
        with pytest.raises(ClientAuthenticationError):
            DefaultAzureCredential(**NO_DEV_TOOLS).get_token(STORAGE)


def test_local_fallback_uses_azurite_without_any_token(azurite_blob_endpoint, monkeypatch):
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", cloudkit.azurite_connection_string(azurite_blob_endpoint))
    svc = blob_service()
    container = svc.get_container_client("identity-lesson")
    if not container.exists():
        container.create_container()
    container.upload_blob("hello.txt", b"no secrets in code", overwrite=True)
    assert container.download_blob("hello.txt").readall() == b"no secrets in code"
