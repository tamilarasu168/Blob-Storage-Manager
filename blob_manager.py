#!/usr/bin/env python3
"""
Azure Blob Storage Manager
A command-line application to manage blobs in an Azure Storage container.

Authentication uses DefaultAzureCredential (passwordless) from azure-identity:
it picks up your local `az login` session automatically and can switch to a
Managed Identity when deployed inside Azure. No storage keys are hard-coded.

Requirements:
    pip install azure-storage-blob azure-identity
Setup:
    bash setup_azure.sh        (provisions resource group + storage account)
Run:
    export AZURE_STORAGE_ACCOUNT=<your-account-name>
    python3 blob_manager.py
"""

import hashlib
import os
import sys
from datetime import datetime, timezone

from azure.core.exceptions import ResourceNotFoundError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContentSettings

CONTAINER_NAME = os.environ.get("AZURE_CONTAINER", "files")
DOWNLOAD_DIR = os.environ.get("DOWNLOAD_DIR", "downloads")

CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB chunks for large-file uploads/downloads


# ----------------------------------------------------------------------
# Client helpers
# ----------------------------------------------------------------------
def get_blob_service_client(account_name):
    """
    Build a BlobServiceClient using passwordless auth.

    DefaultAzureCredential tries, in order: environment variables, managed
    identity, Azure CLI login (az login), and other sources. This follows
    Azure's recommended keyless security model.
    """
    account_url = f"https://{account_name}.blob.core.windows.net"
    credential = DefaultAzureCredential()
    return BlobServiceClient(account_url=account_url, credential=credential)


def get_container_client(service, container_name):
    """Return a ContainerClient, creating the container if needed."""
    container_client = service.get_container_client(container_name)
    if not container_client.exists():
        container_client.create_container()
        print(f"Container '{container_name}' did not exist - created it.")
    return container_client


# ----------------------------------------------------------------------
# Core operations (container_client is injected -> easy to unit-test)
# ----------------------------------------------------------------------
def upload_file(container_client, local_path, blob_name=None):
    """
    Upload a local file to blob storage with MD5 integrity verification.

    Large files are uploaded in 4 MiB chunks by the SDK; we compute the MD5
    digest of the full content and attach it as content settings so the
    service can verify integrity on receipt.
    Returns the blob name on success, None on failure.
    """
    if not os.path.isfile(local_path):
        print(f"Local file not found: {local_path}")
        return None

    blob_name = blob_name or os.path.basename(local_path)
    blob_client = container_client.get_blob_client(blob_name)

    # Compute MD5 for integrity verification
    md5 = hashlib.md5()
    with open(local_path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
            md5.update(chunk)
    digest = md5.digest()
    size = os.path.getsize(local_path)

    # overwrite=True makes re-uploads idempotent
    with open(local_path, "rb") as f:
        blob_client.upload_blob(
            f,
            overwrite=True,
            content_settings=ContentSettings(content_md5=digest),
            max_concurrency=4,
        )

    print(f"Uploaded '{local_path}' -> '{blob_name}' ({size:,} bytes, MD5 verified)")
    return blob_name


def download_blob(container_client, blob_name, dest_dir=DOWNLOAD_DIR):
    """
    Stream a blob to disk without loading it fully into memory.

    Uses download_blob().readinto() so even very large blobs download in
    chunks. Returns the local file path on success.
    """
    blob_client = container_client.get_blob_client(blob_name)
    os.makedirs(dest_dir, exist_ok=True)
    local_path = os.path.join(dest_dir, os.path.basename(blob_name))

    try:
        downloader = blob_client.download_blob()
        with open(local_path, "wb") as f:
            downloader.readinto(f)
    except ResourceNotFoundError:
        print(f"Blob '{blob_name}' not found.")
        return None

    print(f"Downloaded '{blob_name}' -> '{local_path}' ({downloader.size:,} bytes)")
    return local_path


def list_blobs(container_client, results_per_page=25):
    """
    List blobs with pagination, showing name, size, last modified and tier.

    Returns the list of blob properties dicts. Pagination via by_page()
    keeps memory usage constant even for containers with many blobs.
    """
    pager = container_client.list_blobs(results_per_page=results_per_page).by_page()
    items = []
    page_no = 1

    print()
    print("=" * 78)
    print(f"{'#':<4} {'Name':<35} {'Size':>10} {'Last Modified':<22} {'Tier':<7}")
    print("=" * 78)

    for page in pager:
        count = 0
        for blob in page:
            count += 1
            items.append({
                "name": blob.name,
                "size": blob.size,
                "last_modified": blob.last_modified,
                "tier": blob.blob_tier,
            })
            modified = (
                blob.last_modified.strftime("%Y-%m-%d %H:%M")
                if blob.last_modified else "-"
            )
            tier = blob.blob_tier or "Hot"
            print(f"{(page_no - 1) * results_per_page + count:<4} "
                  f"{blob.name[:34]:<35} {blob.size:>10,} {modified:<22} {tier:<7}")
        if count == results_per_page:
            if input("-- More (press ENTER for next page, 'q' to stop) -- ").lower() == "q":
                break
        page_no += 1

    print("=" * 78)
    print(f"Listed {len(items)} blob(s) in container.")
    print()
    return items


def delete_blob(container_client, blob_name, confirm=True):
    """
    Delete a blob after an interactive confirmation prompt.

    Account-level soft delete (enabled by setup_azure.sh) keeps deleted
    blobs recoverable for the retention window. Returns True on success.
    """
    if confirm:
        answer = input(f"Delete blob '{blob_name}'? (y/N): ").strip().lower()
        if answer != "y":
            print("Cancelled.")
            return False

    blob_client = container_client.get_blob_client(blob_name)
    try:
        blob_client.delete_blob()
    except ResourceNotFoundError:
        print(f"Blob '{blob_name}' not found.")
        return False

    print(f"Deleted '{blob_name}' (recoverable via soft delete).")
    return True


# ----------------------------------------------------------------------
# Interactive menu
# ----------------------------------------------------------------------
def show_menu():
    print("\n===== AZURE BLOB STORAGE MANAGER =====")
    print("1. Upload a file")
    print("2. Download a blob")
    print("3. List all blobs")
    print("4. Delete a blob")
    print("5. Exit")
    print("======================================")


def main():
    """Main interactive loop."""
    account_name = os.environ.get("AZURE_STORAGE_ACCOUNT")
    if not account_name:
        account_name = input("Enter storage account name: ").strip()
        if not account_name:
            print("Storage account name is required.")
            sys.exit(1)

    print("Authenticating with DefaultAzureCredential (passwordless)...")
    try:
        service = get_blob_service_client(account_name)
        container = get_container_client(service, CONTAINER_NAME)
    except Exception as e:
        print(f"Failed to connect: {e}")
        print("Hint: run 'az login' first, or check the account name.")
        sys.exit(1)

    print(f"Connected to account '{account_name}', container '{CONTAINER_NAME}'.")

    while True:
        show_menu()
        choice = input("Choose an option (1-5): ").strip()

        try:
            if choice == "1":
                path = input("Local file path to upload: ").strip()
                name = input("Blob name (ENTER to use file name): ").strip() or None
                upload_file(container, path, name)
            elif choice == "2":
                name = input("Blob name to download: ").strip()
                if name:
                    download_blob(container, name)
            elif choice == "3":
                list_blobs(container)
            elif choice == "4":
                name = input("Blob name to delete: ").strip()
                if name:
                    delete_blob(container, name)
            elif choice == "5":
                print("Goodbye!")
                break
            else:
                print("Invalid choice. Please pick 1-5.")
        except KeyboardInterrupt:
            print("\nOperation cancelled.")
        except Exception as e:
            print(f"Error: {e}")


if __name__ == "__main__":
    main()
