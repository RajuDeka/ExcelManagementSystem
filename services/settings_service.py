"""Application configuration persistence service."""

import json
import logging
from pathlib import Path


class SettingsService:
    """Reads and writes the small local JSON configuration file."""

    def __init__(self, config_path: Path) -> None:
        """Initialize the service for the supplied configuration path."""
        self._path = config_path
        self._logger = logging.getLogger(__name__)
        self._defaults = {"app_name": "Excel Management System", "theme": "dark", "page_size": 250,
                          "backup_folder": "backups", "last_directory": "", "last_username": "",
                          "last_opened_file": "", "recent_files": [], "window_geometry": "", "window_state": "",
                          "max_photo_size_mb": 5, "max_photo_dimension": 1600, "photo_id_column": "",
                          "data_mode": "server", "server_url": "", "hidden_columns": [],
                          "server_timeout_seconds": 4, "server_retries": 1, "server_poll_interval_seconds": 5}

    @property
    def directory(self) -> Path:
        """Return the application-data directory containing this configuration file."""
        return self._path.parent

    def load(self) -> dict:
        """Load settings and fall back safely to defaults if needed."""
        # A malformed settings file should never prevent startup.
        if not self._path.exists():
            return self._defaults.copy()
        try:
            values = json.loads(self._path.read_text(encoding="utf-8"))
            return self._defaults | values
        except (OSError, json.JSONDecodeError) as error:
            self._logger.warning("settings_load_failed; using in-memory defaults: %s", error)
            return self._defaults.copy()

    def save(self, settings: dict) -> None:
        """Persist settings to the configured JSON file."""
        # Write UTF-8 JSON with readable indentation.
        self._path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
