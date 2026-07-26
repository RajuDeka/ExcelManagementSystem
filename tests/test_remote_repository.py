"""Tests for LAN client error handling and RemoteRepository integration with FastAPI."""

from email.message import Message
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import pandas as pd
from PIL import Image
import uvicorn

from models.user import UserRole
from repositories.remote_repository import (ApiClient, RemotePermissionError, RemoteRecordConflictError, RemoteRepository,
                                            ServerUnavailableError)
from server.app import create_app
from server.config import ServerConfig
from services.auth_service import AuthService
from services.excel_service import ExcelService


class _Response:
    """Minimal urlopen-compatible JSON response used for deterministic HTTP-client unit tests."""

    def __init__(self, payload: dict) -> None:
        """Store one JSON response and content-type header."""
        self._payload = json.dumps(payload).encode("utf-8")
        self.headers = Message()
        self.headers.add_header("Content-Type", "application/json")

    def read(self) -> bytes:
        """Return encoded response data."""
        return self._payload

    def __enter__(self):
        """Support use as a urlopen context manager."""
        return self

    def __exit__(self, *_args) -> None:
        """Finish context-manager usage without extra cleanup."""


class ApiClientTests(unittest.TestCase):
    """Verify token headers, retry behavior, and friendly offline errors without a real network."""

    def test_token_is_sent_only_from_memory_and_offline_error_is_friendly(self) -> None:
        """Use a mocked transport to validate headers and bounded retry behavior."""
        client = ApiClient("http://192.168.1.10:8000", timeout_seconds=0.5, retries=1)
        client.set_token("session-token")
        with patch("repositories.remote_repository.urlopen", return_value=_Response({"status": "ok"})) as request:
            payload, _headers = client.request("GET", "/health")
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(request.call_args.args[0].get_header("Authorization"), "Bearer session-token")
        with patch("repositories.remote_repository.urlopen", side_effect=URLError("offline")):
            with self.assertRaisesRegex(ServerUnavailableError, "Server unavailable"):
                client.request("GET", "/health")


class RemoteRepositoryIntegrationTests(unittest.TestCase):
    """Exercise RemoteRepository against a real in-process Uvicorn FastAPI server."""

    def setUp(self) -> None:
        """Start a temporary LAN server with an isolated authoritative workbook."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        workbook = self.root / "records.xlsx"
        ExcelService().save_as(pd.DataFrame([{"Employee ID": "EMP-001", "Name": "Ada", "Department": "Operations"}]), workbook)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.config = ServerConfig(data_root=self.root / "server_data", workbook_path=workbook, host="127.0.0.1", port=self.port,
                                   token_secret="remote-repository-tests", token_ttl_minutes=60)
        AuthService(self.config.data_root / "users.json").add_user("admin", "Admin@123", UserRole.ADMIN)
        self._start_server()

    def _start_server(self) -> None:
        """Start a FastAPI server against the same temporary authoritative data directory."""
        self.server = uvicorn.Server(uvicorn.Config(create_app(self.config), host="127.0.0.1", port=self.port, log_level="critical"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(40):
            try:
                ApiClient(f"http://127.0.0.1:{self.port}", retries=0).request("GET", "/health")
                break
            except ServerUnavailableError:
                time.sleep(0.05)
        else:
            self.fail("FastAPI test server did not start.")

    def _stop_server(self) -> None:
        """Stop the active Uvicorn instance before a restart or temporary-directory cleanup."""
        self.server.should_exit = True
        self.thread.join(timeout=5)

    def tearDown(self) -> None:
        """Stop the temporary Uvicorn server before deleting Windows test files."""
        self._stop_server()
        self._temporary_directory.cleanup()

    def _repository(self) -> RemoteRepository:
        """Create and authenticate one remote desktop repository session."""
        repository = RemoteRepository({"server_url": f"http://127.0.0.1:{self.port}", "server_timeout_seconds": 1,
                                       "server_retries": 0, "page_size": 250})
        self.assertEqual(repository.authenticate("admin", "Admin@123").username, "admin")
        repository.refresh()
        return repository

    def test_load_update_and_conflict_use_server_versions(self) -> None:
        """Load records, persist one update, and reject a second stale session with latest record data."""
        first, second = self._repository(), self._repository()
        record_id = first.list_records().index[0]
        stale = second.get_record(record_id)
        values = first.get_record(record_id)
        values["Name"] = "Ada Server Update"
        first.update_record(record_id, values)
        self.assertEqual(first.search_records("server update").iloc[0]["Name"], "Ada Server Update")
        stale["Department"] = "Stale Change"
        with self.assertRaises(RemoteRecordConflictError) as conflict:
            second.update_record(record_id, stale)
        self.assertEqual(conflict.exception.latest_record["values"]["Name"], "Ada Server Update")

    def test_poll_detects_external_version_change_without_downloading_until_refresh(self) -> None:
        """Use the lightweight version endpoint before explicitly refreshing changed cached records."""
        first, second = self._repository(), self._repository()
        record_id = first.list_records().index[0]
        initial_version = second.get_data_version()
        values = first.get_record(record_id)
        values["Remarks"] = "Changed remotely"
        first.update_record(record_id, values)
        self.assertGreater(second.poll_data_version(), initial_version)
        self.assertEqual(second.list_records().iloc[0]["Remarks"], "")
        second.refresh()
        self.assertEqual(second.get_record(record_id)["Remarks"], "Changed remotely")

    def test_photo_uploaded_by_one_client_is_cached_and_retrieved_by_another(self) -> None:
        """Keep source images local to PC 1 while PC 2 receives bytes solely from the authenticated API."""
        first, second = self._repository(), self._repository()
        record_id = first.list_records().index[0]
        source = self.root / "pc1-selected-photo.png"
        Image.new("RGB", (32, 24), "purple").save(source)
        expected = source.read_bytes()
        first.upload_photo(record_id, source)
        self.assertFalse((self.root / "data" / "photos").exists())

        second.refresh()
        downloaded = second.get_photo(record_id)
        self.assertEqual(downloaded, expected)
        self.assertEqual(second.get_photo(record_id), expected)
        self.assertEqual(len(second._photo_cache), 1)

        self._stop_server()
        self._start_server()
        second.refresh()
        self.assertEqual(second.get_photo(record_id), expected)

        replacement = self.root / "pc1-replacement.png"
        Image.new("RGB", (32, 24), "orange").save(replacement)
        first.upload_photo(record_id, replacement)
        second.refresh()
        self.assertEqual(second.get_photo(record_id), replacement.read_bytes())
        self.assertEqual(len(second._photo_cache), 1)

    def test_viewer_cannot_upload_or_replace_server_photos(self) -> None:
        """Enforce photo mutation permissions on the server even when a client calls the API directly."""
        admin = self._repository()
        admin.add_user("viewer", "ViewerPass1", UserRole.VIEWER)
        viewer = RemoteRepository({"server_url": f"http://127.0.0.1:{self.port}", "server_timeout_seconds": 1,
                                   "server_retries": 0, "page_size": 250})
        viewer.authenticate("viewer", "ViewerPass1")
        viewer.refresh()
        source = self.root / "viewer-photo.png"
        Image.new("RGB", (16, 16), "black").save(source)
        with self.assertRaises(RemotePermissionError):
            viewer.upload_photo(viewer.list_records().index[0], source)
