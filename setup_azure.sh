#!/bin/bash
# Provision Azure resources for the Blob Storage Manager.
# Requires: Azure CLI (az) installed and `az login` completed.

set -e

# --- Configuration (edit or export before running) ---
LOCATION="${LOCATION:-centralindia}"
RESOURCE_GROUP="${RESOURCE_GROUP:-rg-blobmanager}"
STORAGE_ACCOUNT="${STORAGE_ACCOUNT:-stblobmanager$RANDOM}"   # must be globally unique, lowercase
CONTAINER="${CONTAINER:-files}"

echo "=== Azure Blob Storage Manager - provisioning ==="
echo "Location:        $LOCATION"
echo "Resource group:  $RESOURCE_GROUP"
echo "Storage account: $STORAGE_ACCOUNT"
echo "Container:       $CONTAINER"
echo ""

# --- 1. Resource group ---
echo "[1/6] Creating resource group..."
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none

# --- 2. Storage account (v2, LRS) ---
echo "[2/6] Creating storage account..."
az storage account create \
  --name "$STORAGE_ACCOUNT" \
  --resource-group "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --sku Standard_LRS \
  --kind StorageV2 \
  --allow-blob-public-access false \
  --output none

# --- 3. Enable versioning + soft delete (accidental deletion protection) ---
echo "[3/6] Enabling versioning and soft delete..."
az storage account blob-service-properties update \
  --account-name "$STORAGE_ACCOUNT" \
  --resource-group "$RESOURCE_GROUP" \
  --enable-versioning true \
  --enable-delete-retention true \
  --delete-retention-days 7 \
  --output none

# --- 4. Container ---
echo "[4/6] Creating container '$CONTAINER'..."
az storage container create \
  --account-name "$STORAGE_ACCOUNT" \
  --name "$CONTAINER" \
  --auth-mode login \
  --output none

# --- 5. RBAC: assign Storage Blob Data Contributor to the current user ---
echo "[5/6] Assigning 'Storage Blob Data Contributor' role to current user..."
USER_ID=$(az ad signed-in-user show --query id -o tsv 2>/dev/null || true)
SCOPE="/subscriptions/$(az account show --query id -o tsv)/resourceGroups/$RESOURCE_GROUP/providers/Microsoft.Storage/storageAccounts/$STORAGE_ACCOUNT"

if [ -n "$USER_ID" ]; then
  az role assignment create \
    --role "Storage Blob Data Contributor" \
    --assignee "$USER_ID" \
    --scope "$SCOPE" \
    --output none
  echo "  Role assigned to $USER_ID at storage account scope (least privilege)."
else
  echo "  WARNING: could not resolve signed-in user; assign the role manually:"
  echo "  az role assignment create --role 'Storage Blob Data Contributor' --assignee <user-or-sp-id> --scope \"$SCOPE\""
fi

# --- 6. Summary ---
echo "[6/6] Done!"
echo ""
echo "Next steps:"
echo "  export AZURE_STORAGE_ACCOUNT=$STORAGE_ACCOUNT"
echo "  export AZURE_CONTAINER=$CONTAINER"
echo "  az login   # if not already logged in"
echo "  python3 blob_manager.py"
