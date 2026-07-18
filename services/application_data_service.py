"""Persistent local storage paths shared by source and packaged application runs."""

import os
import shutil
from pathlib import Path


class ApplicationDataService:
    """Prepares a writable application-data directory and migrates local JSON files once."""

    _MIGRATED_FILES = ("users.json", "config.json")

    def __init__(self, application_name: str = "Excel Management System") -> None:
        """Initialize the service with the Windows application-data folder name."""
        self._application_name = application_name

    def prepare(self, legacy_directory: Path, local_app_data: Path | None = None) -> Path:
        """Return stable writable storage, copying legacy JSON files when it is first created."""
        # Source runs and EXE runs have different executable folders, but share LocalAppData.
        base_directory = local_app_data or self._local_app_data_directory()
        if base_directory is None:
            return legacy_directory
        destination = base_directory / self._application_name
        try:
            destination.mkdir(parents=True, exist_ok=True)
            self._migrate_files(legacy_directory, destination)
            return destination
        except OSError:
            # A portable or restricted installation can continue using its original folder.
            return legacy_directory

    @staticmethod
    def _local_app_data_directory() -> Path | None:
        """Return the current Windows local application-data directory when available."""
        # LOCALAPPDATA is standard on supported Windows installations.
        value = os.environ.get("LOCALAPPDATA", "").strip()
        return Path(value) if value else None

    def _migrate_files(self, legacy_directory: Path, destination: Path) -> None:
        """Copy existing local preferences only when the shared copy does not already exist."""
        # Never overwrite an account file that was already updated by another app launch.
        for name in self._MIGRATED_FILES:
            source, target = legacy_directory / name, destination / name
            if source.exists() and not target.exists():
                shutil.copy2(source, target)
