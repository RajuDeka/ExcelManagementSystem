"""Persistent local storage paths shared by source and packaged application runs."""

import os
import shutil
import logging
from pathlib import Path


class ApplicationDataService:
    """Prepares a writable application-data directory and migrates local JSON files once."""

    _MIGRATED_FILES = ("users.json", "config.json")

    def __init__(self, application_name: str = "Excel Management System") -> None:
        """Initialize the service with the Windows application-data folder name."""
        self._application_name = application_name
        self._logger = logging.getLogger(__name__)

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
            self._migrate_photo_directory(legacy_directory, destination)
            (destination / "data" / "photos").mkdir(parents=True, exist_ok=True)
            return destination
        except OSError as error:
            # A portable or restricted installation can continue using its original folder.
            self._logger.warning("application_data_prepare_failed; using legacy directory: %s", error)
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

    @staticmethod
    def _migrate_photo_directory(legacy_directory: Path, destination: Path) -> None:
        """Copy managed profile photos once when moving from source to application-data storage."""
        # Existing destination photos always win so a newer client-side update is never overwritten.
        source = legacy_directory / "data" / "photos"
        target = destination / "data" / "photos"
        if source.is_dir() and not target.exists():
            shutil.copytree(source, target)
