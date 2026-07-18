"""Tests for stable local storage shared by source and packaged launches."""

import tempfile
import unittest
from pathlib import Path

from services.application_data_service import ApplicationDataService


class ApplicationDataServiceTests(unittest.TestCase):
    """Verify migration never overwrites an established local account store."""

    def setUp(self) -> None:
        """Create isolated source and LocalAppData directories."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.legacy = self.root / "legacy"
        self.local_app_data = self.root / "LocalAppData"
        self.legacy.mkdir()

    def tearDown(self) -> None:
        """Clean up the isolated test directories."""
        self._temporary_directory.cleanup()

    def test_migrates_legacy_accounts_and_settings_once(self) -> None:
        """Copy existing JSON files to one stable directory for future launches."""
        self.legacy.joinpath("users.json").write_text('{"users": []}', encoding="utf-8")
        self.legacy.joinpath("config.json").write_text('{"theme": "dark"}', encoding="utf-8")
        service = ApplicationDataService()
        destination = service.prepare(self.legacy, self.local_app_data)
        self.assertEqual(destination, self.local_app_data / "Excel Management System")
        self.assertEqual(destination.joinpath("users.json").read_text(encoding="utf-8"), '{"users": []}')
        destination.joinpath("users.json").write_text('{"users": ["new"]}', encoding="utf-8")
        service.prepare(self.legacy, self.local_app_data)
        self.assertEqual(destination.joinpath("users.json").read_text(encoding="utf-8"), '{"users": ["new"]}')


if __name__ == "__main__":
    unittest.main()
