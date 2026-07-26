"""Local, Excel-referenced profile-photo storage without GUI dependencies."""

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
from uuid import uuid4

import pandas as pd
from PIL import Image, ImageOps, UnidentifiedImageError

from models.person_fields import PHOTO_PATH_COLUMN

SUPPORTED_IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png"})
_ID_COLUMN_CANDIDATES = (
    "army number", "army no", "service number", "service no", "personnel id", "employee id", "record id", "unique id", "id",
)


class PhotoServiceError(Exception):
    """Raised when a profile photo cannot be safely handled."""


@dataclass(frozen=True, slots=True)
class PhotoChange:
    """Describes a staged replacement or removal that can be finalized or rolled back."""

    relative_path: str
    new_path: Path | None
    archived_paths: tuple[tuple[Path, Path], ...]


class PhotoService:
    """Validates, stores, archives, and locates local person-profile photos."""

    def __init__(self, application_data_root: Path, max_upload_size_mb: int = 5, max_dimension: int = 1600,
                 preferred_id_column: str = "") -> None:
        """Configure local storage and safe image limits for this application installation."""
        self._root = application_data_root
        self._photo_directory = self._root / "data" / "photos"
        self._max_upload_bytes = max(int(max_upload_size_mb), 1) * 1024 * 1024
        self._max_dimension = max(int(max_dimension), 256)
        self._preferred_id_column = preferred_id_column

    @property
    def photo_directory(self) -> Path:
        """Return the local directory that holds managed profile photos."""
        return self._photo_directory

    def resolve_record_id(self, frame: pd.DataFrame, index) -> str:
        """Return a non-empty, unique stable identifier for the selected workbook record."""
        # Photos use IDs rather than names so a rename cannot misassociate a person's image.
        column = self._find_identifier_column(frame)
        if column is None:
            raise PhotoServiceError("Photo management needs a unique ID column such as Army Number or Record ID.")
        value = frame.loc[index, column]
        record_id = self._normalise_cell(value)
        if not record_id:
            raise PhotoServiceError(f"The selected record has no value in the '{column}' ID column.")
        matching = frame[column].map(self._normalise_cell).eq(record_id)
        if int(matching.sum()) != 1:
            raise PhotoServiceError(f"The ID '{record_id}' is duplicated. Resolve duplicate IDs before managing photos.")
        return record_id

    def stage_replacement(self, source: str | Path, record_id: str, current_relative_path: object = "") -> PhotoChange:
        """Copy a validated photo into local storage and archive any previous file until save completes."""
        # A temporary write validates and prepares the new image before any current photo is moved.
        source_path = Path(source)
        suffix = self._validate_source_image(source_path)
        self._photo_directory.mkdir(parents=True, exist_ok=True)
        filename = f"{self._safe_filename_stem(record_id)}{suffix}"
        destination = self._photo_directory / filename
        temporary = self._photo_directory / f".{filename}.{uuid4().hex}.upload{suffix}"
        archives: list[tuple[Path, Path]] = []
        try:
            self._copy_or_resize(source_path, temporary)
            old_path = self.path_for(current_relative_path)
            for path in {destination, old_path}:
                if path is not None and path.exists():
                    archives.append((path, self._archive(path)))
            temporary.replace(destination)
            return PhotoChange(self.relative_path_for(destination), destination, tuple(archives))
        except OSError as error:
            temporary.unlink(missing_ok=True)
            self._restore_archives(archives)
            raise PhotoServiceError("The selected image could not be copied to local photo storage.") from error
        except Exception:
            temporary.unlink(missing_ok=True)
            self._restore_archives(archives)
            raise

    def stage_removal(self, current_relative_path: object) -> PhotoChange:
        """Archive the current photo so removal remains reversible until the record is saved."""
        # Missing files still allow the stale Excel path to be cleared safely.
        current = self.path_for(current_relative_path)
        if current is None or not current.exists():
            return PhotoChange("", None, ())
        try:
            return PhotoChange("", None, ((current, self._archive(current)),))
        except OSError as error:
            raise PhotoServiceError("The existing profile photo could not be removed.") from error

    def finalize(self, change: PhotoChange | None) -> None:
        """Permanently remove archived files after the related Excel value is saved."""
        # Only archived copies are deleted; the current selected photo is never removed here.
        if change is not None:
            for _original, archive in change.archived_paths:
                archive.unlink(missing_ok=True)

    def rollback(self, change: PhotoChange | None) -> None:
        """Undo a staged photo update when the details dialog is cancelled or validation fails."""
        # Remove a newly copied image before restoring the archived previous version.
        if change is None:
            return
        if change.new_path is not None:
            change.new_path.unlink(missing_ok=True)
        self._restore_archives(change.archived_paths)

    def resolve_existing(self, relative_path: object) -> Path | None:
        """Return a verified local image path, or raise a friendly error for unavailable images."""
        # Verifying with Pillow catches a corrupt image before Qt tries to display it.
        path = self.path_for(relative_path)
        if path is None:
            return None
        if not path.exists():
            raise PhotoServiceError("The saved profile photo file is missing.")
        try:
            with Image.open(path) as image:
                image.verify()
        except (OSError, UnidentifiedImageError) as error:
            raise PhotoServiceError("The saved profile photo is corrupt or unsupported.") from error
        return path

    def path_for(self, relative_path: object) -> Path | None:
        """Resolve a stored relative filename/path without allowing traversal outside photo storage."""
        # Old workbooks may contain only a filename; new changes always store data/photos/filename.
        text = self._normalise_cell(relative_path)
        if not text:
            return None
        candidate = Path(text.replace("\\", "/"))
        if candidate.is_absolute() or ".." in candidate.parts:
            raise PhotoServiceError("The saved photo path is invalid.")
        if len(candidate.parts) == 1:
            path = self._photo_directory / candidate.name
        elif candidate.parts[:2] == ("data", "photos") and len(candidate.parts) == 3:
            path = self._root / candidate
        else:
            raise PhotoServiceError("The saved photo path is invalid.")
        if path.suffix.casefold() not in SUPPORTED_IMAGE_SUFFIXES:
            raise PhotoServiceError("The saved profile photo has an unsupported file type.")
        return path

    def relative_path_for(self, path: Path) -> str:
        """Return the portable Excel value for a managed local photo path."""
        return path.relative_to(self._root).as_posix()

    def _find_identifier_column(self, frame: pd.DataFrame):
        """Find the configured or recognized stable-ID column in a workbook frame."""
        normalized = {self._normalise_header(column): column for column in frame.columns}
        preferred = self._normalise_header(self._preferred_id_column)
        if preferred:
            return normalized.get(preferred)
        for candidate in _ID_COLUMN_CANDIDATES:
            column = normalized.get(self._normalise_header(candidate))
            if column is not None:
                return column
        return None

    def _validate_source_image(self, source: Path) -> str:
        """Validate supported type, file size, and decodable image contents before copying."""
        if not source.exists() or not source.is_file():
            raise PhotoServiceError("The selected image file no longer exists.")
        suffix = source.suffix.casefold()
        if suffix not in SUPPORTED_IMAGE_SUFFIXES:
            raise PhotoServiceError("Select a JPG, JPEG, or PNG image.")
        try:
            if source.stat().st_size > self._max_upload_bytes:
                raise PhotoServiceError(f"The selected image exceeds the configured {self._max_upload_bytes // (1024 * 1024)} MB limit.")
            with Image.open(source) as image:
                image.verify()
        except PhotoServiceError:
            raise
        except (OSError, UnidentifiedImageError) as error:
            raise PhotoServiceError("The selected file is not a valid JPG, JPEG, or PNG image.") from error
        return suffix

    def _copy_or_resize(self, source: Path, destination: Path) -> None:
        """Copy normal images unchanged and resize only images that exceed the configured dimensions."""
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            if max(image.size) <= self._max_dimension:
                shutil.copy2(source, destination)
                return
            image.thumbnail((self._max_dimension, self._max_dimension), Image.Resampling.LANCZOS)
            if destination.suffix.casefold() in {".jpg", ".jpeg"}:
                if image.mode not in {"RGB", "L"}:
                    image = image.convert("RGB")
                image.save(destination, "JPEG", quality=92, optimize=True)
            else:
                image.save(destination, "PNG", optimize=True)

    def _archive(self, path: Path) -> Path:
        """Move one previous image to a private temporary archive path."""
        archive = path.with_name(f".{path.name}.{uuid4().hex}.archive")
        path.replace(archive)
        return archive

    @staticmethod
    def _restore_archives(archives: tuple[tuple[Path, Path], ...] | list[tuple[Path, Path]]) -> None:
        """Restore archived files in reverse order after a cancelled or failed operation."""
        for original, archive in reversed(archives):
            if archive.exists():
                archive.replace(original)

    @staticmethod
    def _normalise_header(value: object) -> str:
        """Return a comparison-friendly workbook-header representation."""
        return re.sub(r"[^a-z0-9]+", "", str(value).casefold())

    @staticmethod
    def _normalise_cell(value: object) -> str:
        """Return a safe scalar representation without pandas blank values."""
        return "" if value is None or pd.isna(value) else str(value).strip()

    @staticmethod
    def _safe_filename_stem(record_id: str) -> str:
        """Convert a stable identifier into a safe non-empty Windows filename stem."""
        sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", record_id).strip("._")
        if not sanitized:
            raise PhotoServiceError("The selected record ID cannot be used as a photo filename.")
        return sanitized[:100]
