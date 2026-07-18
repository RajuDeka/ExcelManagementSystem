"""Application configuration persistence service."""

import json
from pathlib import Path


class SettingsService:
    """Reads and writes the small local JSON configuration file."""

    def __init__(self, config_path: Path) -> None:
        """Initialize the service for the supplied configuration path."""
        self._path = config_path
        self._defaults = {"app_name": "Excel Management System", "theme": "light", "page_size": 250,
                          "backup_folder": "backups", "last_directory": "", "last_username": "",
                          "last_opened_file": "", "recent_files": [], "window_geometry": "", "window_state": ""}

    def load(self) -> dict:
        """Load settings and fall back safely to defaults if needed."""
        # A malformed settings file should never prevent startup.
        try:
            values = json.loads(self._path.read_text(encoding="utf-8"))
            return self._defaults | values
        except (OSError, json.JSONDecodeError):
            return self._defaults.copy()

    def save(self, settings: dict) -> None:
        """Persist settings to the configured JSON file."""
        # Write UTF-8 JSON with readable indentation.
        self._path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
