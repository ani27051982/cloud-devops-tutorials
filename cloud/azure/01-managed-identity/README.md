# Managed identity: the orders API with no secrets, a predictable credential, and role assignments checked against what it needs

[![coverage](https://github.com/ani27051982/cloud-devops-tutorials/raw/badges/azure--cloud-azure-01-managed-identity.svg)](https://github.com/ani27051982/cloud-devops-tutorials/actions/workflows/azure.yml)

Author: Animesh Kumar Dubey

> Python 3.13, azure-identity 1.27.1, azure-storage-blob 12.31.1, Azurite 3.38.0 in Docker, pytest 9.2.0. No Azure subscription and no Entra ID calls: tokens come from a local stand-in for the platform's identity endpoint. `make test` from inside this folder (25 unit and regression tests, 5 integration tests).

Builds on the orders service in [apps/orders](../../../apps/orders/). Leads to every other Azure lesson, which authenticate this way. Equivalents: [aws/01-iam-least-privilege](../../aws/01-iam-least-privilege/), [gcp/01-iam-and-service-accounts](../../gcp/01-iam-and-service-accounts/). Related in engineering-tutorials: [system-design/scalability/stateless-services](https://github.com/ani27051982/engineering-tutorials/tree/main/system-design/scalability/stateless-services) (no credentials on disk is part of being replaceable).

![In Azure the orders API asks the identity endpoint for a token and calls Storage with it; role assignments on the exports container, the orders queue and one Key Vault secret authorize the calls. On a laptop and in tests a connection string goes to Azurite with the development key and no token](docs/architecture.png)

*Rendered from [docs/architecture.yaml](docs/architecture.yaml) ([SVG](docs/architecture.svg)). As text:*

```mermaid
sequenceDiagram
  participant A as orders-api (Container Apps)
  participant I as identity endpoint (IDENTITY_ENDPOINT)
  participant E as Microsoft Entra ID
  participant S as Storage (exports container)
  A->>I: GET ?resource=https://storage.azure.com&client_id=... (X-IDENTITY-HEADER)
  I->>E: token for the user-assigned identity
  E-->>I: access token (audience storage)
  I-->>A: access_token, expires_on
  A->>S: PUT blob, Authorization: Bearer ...
  S->>S: role assignment: Storage Blob Data Contributor on exports, condition: no delete
  S-->>A: 201
  Note over A,I: the next get_token for the same audience comes from the cache
```

## The problem

The orders API needs to write exports to Blob Storage, send to a Service Bus queue and read one secret. The first version used the storage account key and a Service Bus connection string in app settings. The second used `DefaultAzureCredential` everywhere and an identity with `Contributor` on the resource group. Each step went wrong:

- **Account keys** grant everything on the account, never expire, and were copied into three pipelines and a laptop. Rotating one broke two services.
- **`DefaultAzureCredential` in production** tries up to 9 credentials in order. A developer's `AZURE_CLIENT_SECRET` left in an app setting silently won over the managed identity (`EnvironmentCredential` is first), so production ran as a developer's app registration until its secret expired.
- **`Contributor` on the resource group** let the API delete the storage account and the Service Bus namespace, and still could not read a blob: Contributor is a control-plane role, and data access needs a `Storage Blob Data *` role. The team then added `Reader`, which also grants no blob reads.
- **Role assignments at subscription scope**: `Key Vault Secrets User` on the subscription reads every secret in every vault.
- **New identity, new assignment, `PrincipalNotFound`**: an assignment created seconds after the identity fails while the directory replicates, unless `principalType` is set.

The first draft of the assignments (`roles/first-draft.json`) has 7 problems; the checker finds all of them.

## When to use it and when not to

**Use it when**

- Code runs on an Azure compute service that supports managed identities (App Service, Functions, Container Apps, AKS with workload identity, VMs) and calls a service that accepts Entra ID tokens (Storage, Service Bus, Key Vault, Cosmos DB data plane, SQL, ACR).
- **User-assigned** when several apps or slots share one identity, or the identity and its role assignments must exist before the app (infrastructure as code creates both, then the app).
- **System-assigned** when the identity should live and die with one resource.

**Do not use it when**

- The caller is outside Azure: use workload identity federation (GitHub Actions OIDC, Kubernetes service account tokens) instead of a client secret.
- The target does not accept Entra ID tokens (some third-party APIs, older SDKs): keep the secret in Key Vault and read it with the identity.
- Tests and local development: no identity endpoint exists there; use emulators with their development keys (this lesson's fallback) or your own `az login`.

## Requirements

**Functional**

- In Azure the service uses `ManagedIdentityCredential` (user-assigned by `AZURE_CLIENT_ID`), never the full chain.
- On a laptop it uses the developer tools in the chain, without the managed identity probe or an interactive browser.
- With `AZURE_STORAGE_CONNECTION_STRING` it uses the connection string (Azurite); without it, it refuses to send a token over plain `http`.
- Tokens are cached per audience; a missing identity fails with an error, not a hang.

**Non-functional (`msi_lesson/roles.py`)**

- Every need (blob read and write on `exports`, send on `orders`, get on `database-url`) is granted by a role at that scope or above (RA001).
- No privileged control-plane role for an application identity (RA002); data roles at resource scope (RA003); no data actions beyond the needs (RA004).
- ABAC conditions use `conditionVersion` 2.0 (RA005); `principalType` set (RA006); unknown roles flagged (RA007); no duplicates (RA008).

## How it works

**Choosing the credential** (`msi_lesson/credential.py`):

```python
def credential(env=None):
    if in_azure(env):   # IDENTITY_ENDPOINT, MSI_ENDPOINT, or AZURE_RUNNING_IN_AZURE=true
        return ManagedIdentityCredential(client_id=env.get("AZURE_CLIENT_ID") or None)
    return DefaultAzureCredential(exclude_managed_identity_credential=True,
                                  exclude_interactive_browser_credential=True)
```

App Service, Functions and Container Apps set `IDENTITY_ENDPOINT` and `IDENTITY_HEADER` in the container. `ManagedIdentityCredential` sends `GET $IDENTITY_ENDPOINT?api-version=2019-08-01&resource=<audience>[&client_id=...]` with the header `X-IDENTITY-HEADER`; on a VM it calls IMDS at `169.254.169.254` instead. Going straight to it removes the chain's surprises and the IMDS probe delay on a laptop.

**The chain, documented and checked.** `CHAIN` lists `DefaultAzureCredential`'s order in azure-identity 1.27 with what each credential reads: Environment, WorkloadIdentity, ManagedIdentity, SharedTokenCache, VisualStudioCode, AzureCli, AzurePowerShell, AzureDeveloperCli, Broker. A unit test builds a real `DefaultAzureCredential` and asserts its credentials appear in that order (azure-identity puts a `FailedDACCredential` placeholder where workload identity is not configured; `chain_names` maps it back). `expected_source(env)` shows from environment variables alone which credential wins, including the case that bit the team: a client secret beats the managed identity.

**The local fallback.** `blob_service()` uses `AZURE_STORAGE_CONNECTION_STRING` when set: Azurite's account and its public development key, no token. Anything else needs an `https://` account URL, because a bearer token over `http` can be replayed by anyone on the path.

**The role assignment checker** (`msi_lesson/roles.py`). Input: the identity, its needs, and assignments in `az role assignment list` shape (`roles/orders-api.json`). `BUILTIN` maps built-in role ids to names and the data actions they grant; `Reader` and `Contributor` grant none. A need is met if some assignment's role grants the action at a scope that `covers` the resource (scopes are paths; a scope covers everything below it, except that a management group's path does not show its subscriptions: such an assignment is flagged by RA003 and proves no need). The lesson's blob assignment is `Storage Blob Data Contributor` with an ABAC condition that removes `blobs/delete`:

```json
"condition": "((!(ActionMatches{'Microsoft.Storage/storageAccounts/blobServices/containers/blobs/delete'})))",
"conditionVersion": "2.0"
```

## Run it

```bash
make check        # the checker on roles/orders-api.json and roles/first-draft.json
make test         # Azurite is started in Docker by the tests
```

## What the tests prove

| Test file | Level | Proves |
|---|---|---|
| `tests/unit/test_azure_identity_roles.py` | unit | the lesson's assignments have no problems; role ids are GUIDs; scope helpers; each rule RA001-RA008 fires on a one-field change (Reader grants no blob reads, a receiver cannot send, a missing condition leaves delete) |
| `tests/unit/test_azure_identity_credential.py` | unit | the installed chain follows the documented order; exclusions shorten it; which source wins for 5 environments; in Azure the service uses `ManagedIdentityCredential`; on a laptop the chain skips it; connection string first, no tokens over `http` |
| `tests/regression/test_azure_identity_report.py` | regression | the 7 problems in the first draft; the documented chain |
| `tests/integration/test_azure_identity_endpoints.py` | integration | the real azure-identity code against a local identity endpoint: `DefaultAzureCredential` falls through to the managed identity with the right header and API version; tokens cached per audience; a user-assigned identity by `client_id`; an unassigned identity raises `ClientAuthenticationError`; the local fallback reads and writes Azurite |

**What is not tested here.** Entra ID itself, token contents and role assignment evaluation in Azure: the checker models the built-in roles it lists, and Azure's own evaluation (deny assignments, conditions beyond the delete exclusion, propagation delay of up to several minutes) is described, not run.

## Failure modes

| What breaks | How it shows here | Fix |
|---|---|---|
| A developer secret wins over the managed identity | `test_expected_source`, the `EnvironmentCredential` case | `ManagedIdentityCredential` directly in Azure; no `AZURE_CLIENT_SECRET` in app settings |
| Contributor or Reader cannot read blobs | RA001 on the first draft | `Storage Blob Data Reader/Contributor` on the container |
| Contributor can delete the account | RA002 | data roles only; control plane belongs to the pipeline's identity |
| Subscription-wide secret access | RA003 | assign at the secret or vault |
| `PrincipalNotFound` right after creating the identity | RA006 | `principalType: ServicePrincipal` |
| 403 for minutes after a correct assignment | not reproducible locally | role assignments take time to propagate; retry with backoff on 403 during deployment, and create assignments before the app starts |
| Wrong user-assigned identity used | `test_user_assigned_identity_is_chosen_by_client_id` | set `AZURE_CLIENT_ID` whenever more than one identity is attached |
| Token sent over `http` | `test_blob_service_prefers_a_connection_string_and_refuses_http_with_tokens` | https account URLs only |

## Real-world notes

- **Disable shared keys** on storage accounts (`allowSharedKeyAccess: false`) once every client uses Entra ID; Azure Policy can enforce it across subscriptions. The same applies to Service Bus (`disableLocalAuth`) and Cosmos DB.
- **Workload identity federation** replaces the last client secrets: GitHub Actions and AKS exchange their own OIDC tokens for Entra tokens, and the `EnvironmentCredential` path disappears from production.
- **Privileged Identity Management** for humans, managed identities for workloads: teams keep standing data access for apps narrow and make human access to the same data just-in-time.
- **Token lifetime.** Managed identity tokens are cached by the platform and the SDK (about 24 hours, refreshed early). Revoking a role assignment does not wait for them to expire: Storage and Service Bus check assignments on each request, once the change has propagated.
