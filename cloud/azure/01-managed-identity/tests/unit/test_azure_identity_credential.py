"""Unit: which credential the service picks, and DefaultAzureCredential's chain order.

Author: Animesh Kumar Dubey

Constructing credentials makes no network call; nothing here asks Entra ID for a token.
"""

import pytest
from azure.identity import DefaultAzureCredential, ManagedIdentityCredential

from msi_lesson.credential import CHAIN, blob_service, chain_names, credential, expected_source, in_azure

ORDER = [name for name, _ in CHAIN]


def is_in_order(names):
    positions = [ORDER.index(n) for n in names]
    return positions == sorted(positions)


def test_the_installed_chain_follows_the_documented_order(monkeypatch):
    for var in ("AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_CLIENT_SECRET", "AZURE_FEDERATED_TOKEN_FILE"):
        monkeypatch.delenv(var, raising=False)
    names = chain_names(DefaultAzureCredential())
    assert set(names) <= set(ORDER) and is_in_order(names)
    assert names[:3] == ["EnvironmentCredential", "WorkloadIdentityCredential", "ManagedIdentityCredential"]


def test_excluding_credentials_shortens_the_chain():
    names = chain_names(DefaultAzureCredential(exclude_managed_identity_credential=True, exclude_cli_credential=True))
    assert "ManagedIdentityCredential" not in names and "AzureCliCredential" not in names


@pytest.mark.parametrize("env,source", [
    ({}, "ManagedIdentityCredential (IMDS probe), then developer tools"),
    ({"IDENTITY_ENDPOINT": "http://127.0.0.1:41741/msi/token", "IDENTITY_HEADER": "h"},
     "ManagedIdentityCredential (App Service endpoint)"),
    ({"AZURE_FEDERATED_TOKEN_FILE": "/var/run/secrets/azure/tokens/azure-identity-token",
      "AZURE_CLIENT_ID": "c", "AZURE_TENANT_ID": "t"}, "WorkloadIdentityCredential"),
    # a developer secret left in an app setting wins over the managed identity
    ({"AZURE_TENANT_ID": "t", "AZURE_CLIENT_ID": "c", "AZURE_CLIENT_SECRET": "s",
      "IDENTITY_ENDPOINT": "http://127.0.0.1:41741/msi/token", "IDENTITY_HEADER": "h"}, "EnvironmentCredential"),
    ({"MSI_ENDPOINT": "http://localhost:50342/oauth2/token"}, "ManagedIdentityCredential (Cloud Shell)"),
])
def test_expected_source(env, source):
    assert expected_source(env) == source


def test_in_azure_the_service_uses_managed_identity_directly():
    env = {"IDENTITY_ENDPOINT": "http://127.0.0.1:41741/msi/token", "IDENTITY_HEADER": "h"}
    assert in_azure(env) and isinstance(credential(env), ManagedIdentityCredential)


def test_on_a_laptop_the_chain_skips_managed_identity():
    cred = credential({})
    assert isinstance(cred, DefaultAzureCredential)
    assert "ManagedIdentityCredential" not in chain_names(cred)


def test_blob_service_prefers_a_connection_string_and_refuses_http_with_tokens():
    cs = ("DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=a2V5;"
          "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;")
    assert blob_service(env={"AZURE_STORAGE_CONNECTION_STRING": cs}).account_name == "devstoreaccount1"
    with pytest.raises(ValueError, match="https"):
        blob_service("http://stordersexports.blob.core.windows.net", env={})
    with pytest.raises(ValueError, match="AZURE_STORAGE_ACCOUNT_URL"):
        blob_service(env={})
