# Azure Blob Storage setup

Shortsmith works with local Docker volumes immediately. Use Azure Blob Storage when you want your source videos and exported clips stored in your Azure account. SQLite job metadata and worker scratch files still need the shared Docker volume.

## 1. Create storage in the Azure portal

1. Open **Storage accounts → Create** and choose your subscription and a resource group.
2. Give the account a globally unique name (lowercase letters/numbers). Choose a region near your processing machine, **Standard** performance, and **LRS** redundancy for a simple starting setup. Review Azure's displayed cost estimate before creating it.
3. Keep secure transfer required. Disable anonymous/public blob access. For private-network deployments, arrange private endpoints or firewall access for the API and worker before testing.
4. Open the account → **Data storage → Containers → + Container**. Name it `shortsmith` and keep the access level **Private (no anonymous access)**.

The app expects this container to exist. It does not change account/container permissions.

## 2. Choose authentication

### Local Docker: connection string

For the simplest local setup, open **Security + networking → Access keys** and copy a connection string into the project's ignored `.env` file:

```dotenv
STORAGE_BACKEND=azure
AZURE_STORAGE_CONTAINER=shortsmith
AZURE_STORAGE_CONNECTION_STRING="<your connection string>"
```

Do not paste it into the browser UI, source code, or Git. It grants broad storage-account access; rotate it if disclosed. If account shared-key access is disabled, use service principal credentials below instead.

### Local Docker: service principal

Use an existing Entra application/service principal or create one through your organization's approved process. In the storage account's **Access control (IAM)**, grant that identity **Storage Blob Data Contributor**, scoped as narrowly as practical. A generic management-plane Contributor role alone does not grant blob-data access.

```dotenv
STORAGE_BACKEND=azure
AZURE_STORAGE_ACCOUNT_URL=https://<account-name>.blob.core.windows.net
AZURE_STORAGE_CONTAINER=shortsmith
AZURE_STORAGE_CONNECTION_STRING=
AZURE_TENANT_ID=<directory-tenant-id>
AZURE_CLIENT_ID=<application-client-id>
AZURE_CLIENT_SECRET=<application-secret-value>
```

Docker Compose passes these environment variables to the API and worker. `DefaultAzureCredential` uses them. An `az login` session on the Windows host is not automatically available inside Docker containers. Role assignments may take several minutes to propagate.

### Hosted on Azure: managed identity

Prefer managed identity for a hosted app. Enable it on the API and worker compute resources, grant the identities **Storage Blob Data Contributor** on the container/account, and set:

```dotenv
STORAGE_BACKEND=azure
AZURE_STORAGE_ACCOUNT_URL=https://<account-name>.blob.core.windows.net
AZURE_STORAGE_CONTAINER=shortsmith
AZURE_STORAGE_CONNECTION_STRING=
AZURE_CLIENT_SECRET=
```

`DefaultAzureCredential` can use the resource's identity without a stored account key. Identity availability depends on the chosen Azure compute service. API and worker both need read/write access. User-assigned identities need their client ID configured as appropriate for that service.

## 3. Restart and verify

```powershell
docker compose up -d --force-recreate api worker
docker compose logs -f api worker
```

Upload a short spoken video, wait for completion, preview and download an export. In the Azure container you should see:

```text
<job-id>/source
<job-id>/clips/1.mp4
<job-id>/clips/2.mp4
```

The UI's storage label reports configuration, not a successful Azure authentication check; a real upload/download is the verification. No Azure credentials are sent to the frontend. Blob URLs remain private, and the backend serves clip data.

Changing storage backends does not migrate existing files. Existing job records refer to the backend under which they were created; keep that configuration stable or migrate the objects before switching. Do not enable an Azure lifecycle deletion policy until you also have a plan for cleaning up the corresponding job records.

## Hosting the whole app

For an initial private deployment, one Linux Azure VM with Docker Compose and a persistent disk matches the supplied single-host architecture. Protect access with authentication or a private network. A public multi-user deployment needs application authentication and per-user ownership checks, not just a storage container.

Container Apps or another independently scaled API/worker setup will require shared database changes (for example, PostgreSQL), durable queue connectivity, suitable CPU/memory/time limits, and model storage. Blob Storage alone does not host or execute Python, Whisper, FFmpeg, Redis, or the frontend. This repository does not provision paid Azure resources.

## Troubleshooting

| Error | Check |
| --- | --- |
| `ContainerNotFound` | Create the private container and match `AZURE_STORAGE_CONTAINER`. |
| `AuthorizationPermissionMismatch` / 403 | Blob Data Contributor role, identity selection, firewall rules, shared-key policy, and role propagation. |
| Credential unavailable | The credentials must be accessible inside both containers. A host `az login` is insufficient. |
| Upload succeeds, processing fails | Worker has the same storage environment and shared `/data` volume as API. |
| Preview missing after changing storage | Existing objects are still in the previous storage backend. |

References: [Microsoft's Python Blob Storage quickstart](https://learn.microsoft.com/azure/storage/blobs/storage-quickstart-blobs-python) and [authorization with Microsoft Entra ID](https://learn.microsoft.com/azure/storage/blobs/authorize-access-azure-active-directory).
