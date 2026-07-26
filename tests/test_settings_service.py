"""Tests for persisted desktop preference defaults."""

import tempfile
import unittest
from pathlib import Path

from services.settings_service import SettingsService


class SettingsServiceTests(unittest.TestCase):
    """Verify the UI can persist its desktop polish preferences locally."""

    def test_defaults_include_recent_file_and_window_state_preferences(self) -> None:
        """Return recent-file, last-file, geometry, state, and theme defaults."""
        # A missing config should still supply every main-window preference safely.
        with tempfile.TemporaryDirectory() as directory:
            settings = SettingsService(Path(directory) / "config.json").load()
        self.assertEqual(settings["theme"], "dark")
        self.assertEqual(settings["recent_files"], [])
        self.assertEqual(settings["last_opened_file"], "")
        self.assertEqual(settings["window_geometry"], "")
        self.assertEqual(settings["window_state"], "")
        self.assertEqual(settings["data_mode"], "server")
        self.assertEqual(settings["server_url"], "")


if __name__ == "__main__":
    unittest.main()
