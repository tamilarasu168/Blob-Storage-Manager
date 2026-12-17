"""
Local unit tests for blob_manager core functions with a mocked Azure SDK.
No Azure account or network needed.

Run:  python3 tests/test_local.py
"""

import hashlib
import io
import os
import sys
import tempfile
import unittest
import importlib.util
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, call

BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def load_module(name, rel_path):
    """Load blob_manager by file path (project has no package structure)."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(BASE, rel_path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bm = load_module("blob_manager", "blob_manager.py")


class MockBlobProperties:
    """Mimics azure.storage.blob.BlobProperties."""
    def __init__(self, name, size, last_modified, tier="Hot"):
        self.name = name
        self.size = size
        self.last_modified = last_modified
        self.blob_tier = tier


class FakePager:
    """Mimics ItemPaged.by_page(): iterable of iterables."""
    def __init__(self, items, per_page):
        self._pages = [items[i:i + per_page] for i in range(0, len(items), per_page)]

    def __iter__(self):
        return iter(self._pages)


def make_container_client(blobs=None):
    """Build a mock ContainerClient with get_blob_client factory."""
    container = MagicMock()
    blob_clients = {}

    def get_blob_client(name):
        if name not in blob_clients:
            bc = MagicMock()
            bc.blob_name = name
            blob_clients[name] = bc
        return blob_clients[name]

    container.get_blob_client.side_effect = get_blob_client
    container._blob_clients = blob_clients
    return container


class TestUploadFile(unittest.TestCase):
    def setUp(self):
        self.container = make_container_client()
        # Temp local file with known content
        self.tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".txt")
        self.content = b"hello azure blob manager" * 1000
        self.tmp.write(self.content)
        self.tmp.close()

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_upload_success_returns_blob_name(self):
        result = bm.upload_file(self.container, self.tmp.name)
        self.assertEqual(result, os.path.basename(self.tmp.name))
        bc = self.container._blob_clients[result]
        bc.upload_blob.assert_called_once()

    def test_upload_sets_md5_content_settings(self):
        bm.upload_file(self.container, self.tmp.name)
        bc = self.container._blob_clients[os.path.basename(self.tmp.name)]
        kwargs = bc.upload_blob.call_args.kwargs
        settings = kwargs["content_settings"]
        expected_md5 = hashlib.md5(self.content).digest()
        self.assertEqual(settings.content_md5, expected_md5)

    def test_upload_custom_blob_name(self):
        result = bm.upload_file(self.container, self.tmp.name, blob_name="custom.bin")
        self.assertEqual(result, "custom.bin")

    def test_upload_missing_file_returns_none(self):
        result = bm.upload_file(self.container, "/no/such/file.txt")
        self.assertIsNone(result)

    def test_upload_overwrite_true(self):
        bm.upload_file(self.container, self.tmp.name)
        bc = self.container._blob_clients[os.path.basename(self.tmp.name)]
        self.assertTrue(bc.upload_blob.call_args.kwargs["overwrite"])


class TestDownloadBlob(unittest.TestCase):
    def setUp(self):
        self.container = make_container_client()
        self.dest = tempfile.mkdtemp()

    def test_download_streams_to_file(self):
        payload = b"downloaded content"
        downloader = MagicMock()
        downloader.size = len(payload)
        downloader.readinto.side_effect = lambda fh: fh.write(payload)
        bc = self.container.get_blob_client("file.txt")
        bc.download_blob.return_value = downloader

        path = bm.download_blob(self.container, "file.txt", dest_dir=self.dest)
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), payload)
        self.assertTrue(bc.download_blob.called)

    def test_download_missing_blob_returns_none(self):
        bc = self.container.get_blob_client("ghost.txt")
        bc.download_blob.side_effect = bm.ResourceNotFoundError("gone")
        result = bm.download_blob(self.container, "ghost.txt", dest_dir=self.dest)
        self.assertIsNone(result)


class TestListBlobs(unittest.TestCase):
    def test_list_returns_all_items(self):
        container = MagicMock()
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        items = [
            MockBlobProperties("a.txt", 100, now, "Hot"),
            MockBlobProperties("b/c.png", 2048, now, "Cool"),
            MockBlobProperties("d.zip", 5, now, None),
        ]
        pager = MagicMock()
        pager.by_page.return_value = FakePager(items, per_page=25)
        container.list_blobs.return_value = pager

        result = bm.list_blobs(container, results_per_page=25)
        self.assertEqual(len(result), 3)
        self.assertEqual(result[0]["name"], "a.txt")
        self.assertEqual(result[1]["tier"], "Cool")
        # None tier defaults to Hot for display, stored as None
        self.assertIsNone(result[2]["tier"])

    def test_list_pagination_requests_page_size(self):
        container = MagicMock()
        pager = MagicMock()
        pager.by_page.return_value = FakePager([], per_page=10)
        container.list_blobs.return_value = pager
        bm.list_blobs(container, results_per_page=10)
        container.list_blobs.assert_called_with(results_per_page=10)


class TestDeleteBlob(unittest.TestCase):
    def setUp(self):
        self.container = make_container_client()

    @patch("builtins.input", return_value="y")
    def test_delete_confirmed(self, _mock_input):
        ok = bm.delete_blob(self.container, "old.txt", confirm=True)
        self.assertTrue(ok)
        self.container._blob_clients["old.txt"].delete_blob.assert_called_once()

    @patch("builtins.input", return_value="n")
    def test_delete_cancelled(self, _mock_input):
        bc = self.container.get_blob_client("old.txt")  # pre-register
        ok = bm.delete_blob(self.container, "old.txt", confirm=True)
        self.assertFalse(ok)
        bc.delete_blob.assert_not_called()

    def test_delete_without_confirm(self):
        ok = bm.delete_blob(self.container, "old.txt", confirm=False)
        self.assertTrue(ok)

    @patch("builtins.input", return_value="y")
    def test_delete_missing_blob(self, _mock_input):
        bc = self.container.get_blob_client("ghost.txt")  # pre-register
        bc.delete_blob.side_effect = bm.ResourceNotFoundError("gone")
        ok = bm.delete_blob(self.container, "ghost.txt", confirm=True)
        self.assertFalse(ok)


class TestGetContainerClient(unittest.TestCase):
    def test_existing_container_not_created(self):
        service = MagicMock()
        cc = MagicMock()
        cc.exists.return_value = True
        service.get_container_client.return_value = cc
        result = bm.get_container_client(service, "files")
        cc.create_container.assert_not_called()
        self.assertIs(result, cc)

    def test_missing_container_created(self):
        service = MagicMock()
        cc = MagicMock()
        cc.exists.return_value = False
        service.get_container_client.return_value = cc
        result = bm.get_container_client(service, "files")
        cc.create_container.assert_called_once_with()


if __name__ == "__main__":
    unittest.main(verbosity=2)
