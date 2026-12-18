"""Which credential the orders service uses, in Azure and on a laptop.

Author: Animesh Kumar Dubey

``DefaultAzureCredential`` tries a chain of credentials in a fixed order and uses the
first that can produce a token. That is convenient on a laptop and slow and surprising
in production: on a VM without an identity it waits for the IMDS probe, and a developer
variable left in an app setting silently wins over the managed identity. So:

* in Azure (the hosting platform sets ``IDENTITY_ENDPOINT`` or ``MSI_ENDPOINT``, or the
  app says ``AZURE_RUNNING_IN_AZURE=true`` on a VM), use ``ManagedIdentityCredential``
  directly, with ``AZURE_CLIENT_ID`` for a user-assigned identity;
* on a laptop, use the developer tools in the chain but never the managed identity probe
  and never an interactive browser;
* with ``AZURE_STORAGE_CONNECTION_STRING`` set (Azurite, tests), use the connection string
  and no token at all.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

# The order DefaultAzureCredential tries (azure-identity 1.27). Earlier wins.
CHAIN = (
    ("EnvironmentCredential", "AZURE_TENANT_ID + AZURE_CLIENT_ID + AZURE_CLIENT_SECRET (or a certificate)"),
    ("WorkloadIdentityCredential", "AZURE_FEDERATED_TOKEN_FILE + AZURE_CLIENT_ID + AZURE_TENANT_ID (AKS workload identity)"),
    ("ManagedIdentityCredential", "IDENTITY_ENDPOINT/IDENTITY_HEADER (App Service, Functions, Container Apps) or IMDS 169.254.169.254 (VMs)"),
    ("SharedTokenCacheCredential", "the MSAL token cache Visual Studio writes (Windows)"),
    ("VisualStudioCodeCredential", "the Azure Resources extension's sign-in"),
    ("AzureCliCredential", "az login"),
    ("AzurePowerShellCredential", "Connect-AzAccount"),
    ("AzureDeveloperCliCredential", "azd auth login"),
    ("BrokerCredential", "the operating system's broker (Windows WAM), when azure-identity-broker is installed"),
)
# azure-identity puts a placeholder in the chain when workload identity is not configured.
PLACEHOLDERS = {"FailedDACCredential": "WorkloadIdentityCredential"}


def chain_names(credential) -> list[str]:
    """The credentials a DefaultAzureCredential instance will try, by documented name."""
    return [PLACEHOLDERS.get(type(c).__name__, type(c).__name__) for c in credential.credentials]


def in_azure(env: Mapping[str, str]) -> bool:
    return bool(env.get("IDENTITY_ENDPOINT") or env.get("MSI_ENDPOINT")
                or env.get("AZURE_RUNNING_IN_AZURE", "").lower() == "true")


def expected_source(env: Mapping[str, str]) -> str:
    """What DefaultAzureCredential would pick from environment variables alone."""
    if env.get("AZURE_TENANT_ID") and env.get("AZURE_CLIENT_ID") and (
            env.get("AZURE_CLIENT_SECRET") or env.get("AZURE_CLIENT_CERTIFICATE_PATH")):
        return "EnvironmentCredential"
    if env.get("AZURE_FEDERATED_TOKEN_FILE") and env.get("AZURE_CLIENT_ID") and env.get("AZURE_TENANT_ID"):
        return "WorkloadIdentityCredential"
    if env.get("IDENTITY_ENDPOINT") and env.get("IDENTITY_HEADER"):
        return "ManagedIdentityCredential (App Service endpoint)"
    if env.get("IDENTITY_ENDPOINT") and env.get("IMDS_ENDPOINT"):
        return "ManagedIdentityCredential (Azure Arc)"
    if env.get("MSI_ENDPOINT"):
        return "ManagedIdentityCredential (Cloud Shell)"
    return "ManagedIdentityCredential (IMDS probe), then developer tools"


def credential(env: Mapping[str, str] | None = None):
    """The credential the orders service uses: see the module docstring."""
    from azure.identity import DefaultAzureCredential, ManagedIdentityCredential

    env = os.environ if env is None else env
    if in_azure(env):
        return ManagedIdentityCredential(client_id=env.get("AZURE_CLIENT_ID") or None)
    return DefaultAzureCredential(exclude_managed_identity_credential=True,
                                  exclude_interactive_browser_credential=True)


def blob_service(account_url: str | None = None, env: Mapping[str, str] | None = None):
    """A BlobServiceClient: the connection string when one is set (Azurite), else a token credential."""
    from azure.storage.blob import BlobServiceClient

    env = os.environ if env is None else env
    if env.get("AZURE_STORAGE_CONNECTION_STRING"):
        return BlobServiceClient.from_connection_string(env["AZURE_STORAGE_CONNECTION_STRING"])
    url = account_url or env.get("AZURE_STORAGE_ACCOUNT_URL")
    if not url:
        raise ValueError("set AZURE_STORAGE_ACCOUNT_URL (https://<account>.blob.core.windows.net)")
    if not url.startswith("https://"):
        raise ValueError("token credentials are only sent over https")
    return BlobServiceClient(url, credential=credential(env))
