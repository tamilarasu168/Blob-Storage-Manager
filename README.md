[README (2).md](https://github.com/user-attachments/files/36479959/README.2.md)
# Azure Blob Storage Manager

A beginner-friendly command-line application to manage blobs in an Azure Storage container, written in pure Python with the official Azure SDK. Follows Azure's recommended **passwordless security model** — no storage keys are ever hard-coded.

## Features

- Upload files with **MD5 integrity verification** (4 MiB chunked uploads)
- Download blobs via **streaming** (`readinto`) — works for large files
- List blobs with **pagination**, showing name, size, last-modified, and access tier (Hot/Cool/Archive)
- Delete blobs with a confirmation prompt (recoverable via account-level soft delete)
- Passwordless auth via `DefaultAzureCredential` (az login locally, Managed Identity in Azure)
- Auto-creates the container if it doesn't exist
- 15 local unit tests with a mocked Azure SDK (no Azure account needed)

## Project Structure

```
blob-storage-manager-azure/
├── blob_manager.py       # Main CLI application
├── setup_azure.sh        # Provisions resource group, storage account, container, RBAC
├── requirements.txt      # azure-storage-blob, azure-identity
├── tests/test_local.py   # 15 unit tests (mocked SDK)
├── .gitignore
└── README.md
```

## Prerequisites

1. **Azure CLI** — https://aka.ms/azure-cli
2. **Python 3.9+**
3. An Azure subscription (free tier works)

## Quick Start

### 1. Provision Azure resources (one time)

```bash
az login
bash setup_azure.sh
```

The script creates: resource group `rg-blobmanager`, a StorageV2 account with **versioning + 7-day soft delete** enabled, container `files`, and assigns the **Storage Blob Data Contributor** role to your user at the storage-account scope (least privilege, no keys).

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Run

```bash
export AZURE_STORAGE_ACCOUNT=<your-account-name>
export AZURE_CONTAINER=files          # optional, default: files
az login                              # if not already logged in
python3 blob_manager.py
```

## Usage Example

```
===== AZURE BLOB STORAGE MANAGER =====
1. Upload a file
2. Download a blob
3. List all blobs
4. Delete a blob
5. Exit
======================================
Choose an option (1-5): 1
Local file path to upload: report.pdf
Uploaded 'report.pdf' -> 'report.pdf' (1,204,883 bytes, MD5 verified)
```

## Security Model

| Concern | Approach |
|---|---|
| Authentication | `DefaultAzureCredential` (env vars → managed identity → az login) |
| Authorization | Azure RBAC: `Storage Blob Data Contributor` scoped to the storage account |
| Keys | Never used — `allow-blob-public-access` disabled |
| Deletion safety | Versioning + 7-day soft delete at account level |

## Run Tests

```bash
python3 tests/test_local.py
```

Tests cover: upload MD5 verification, custom blob names, missing files, streamed downloads, missing blobs, list pagination, delete confirm/cancel/missing, and container auto-creation.

## Cleanup (avoid charges)

```bash
az group delete --name rg-blobmanager --yes --no-wait
```

## Concepts Demonstrated

- Azure Blob Storage with `BlobServiceClient` / `ContainerClient` / `BlobClient`
- Passwordless authentication with `azure-identity`
- Azure RBAC least-privilege role assignment
- Chunked upload/download and MD5 integrity verification
- Paginated listing with access-tier awareness
- Infrastructure provisioning via Azure CLI
- Unit testing cloud SDK code with mocks and dependency injection

## Ideas to Extend

1. Blob tier management (move blobs Hot → Cool → Archive)
2. Sync a local folder (upload only changed files)
3. Generate time-limited SAS tokens for sharing
4. Async uploads with `aio` SDK variant
5. Progress bars with `rich` or `tqdm`
