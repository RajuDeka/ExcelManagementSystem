"""Tests for local profile-photo validation and storage behavior."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd
from PIL import Image

from services.excel_service import ExcelService
from services.photo_service import PhotoService, PhotoServiceError


class PhotoServiceTests(unittest.TestCase):
    """Verify managed files remain safe, portable, and tied to unique record IDs."""

    def setUp(self) -> None:
        """Create isolated image and application-data directories."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.source = self.root / "source.jpg"
        Image.new("RGB", (80, 50), "navy").save(self.source, "JPEG")
        self.service = PhotoService(self.root, max_upload_size_mb=1, max_dimension=100)
        self.frame = pd.DataFrame({"Army Number": ["EX001", "EX002"], "Name": ["Ada", "Grace"]})

    def tearDown(self) -> None:
        """Remove the temporary photo fixture directory."""
        self._temporary_directory.cleanup()

    def test_uploading_valid_image_stores_relative_path_and_survives_restart(self) -> None:
        """Copy a valid image to data/photos and resolve it with a fresh service instance."""
        record_id = self.service.resolve_record_id(self.frame, 0)
        change = self.service.stage_replacement(self.source, record_id)
        self.service.finalize(change)
        self.assertEqual(change.relative_path, "data/photos/EX001.jpg")
        self.assertTrue(self.root.joinpath(change.relative_path).exists())
        restarted = PhotoService(self.root)
        self.assertEqual(restarted.resolve_existing(change.relative_path), self.root / change.relative_path)

    def test_photo_path_round_trips_through_excel_and_application_restart(self) -> None:
        """Keep the relative PhotoPath in Excel so a restarted application can restore the image."""
        change = self.service.stage_replacement(self.source, "EX001")
        self.service.finalize(change)
        workbook = self.root / "people.xlsx"
        frame = self.frame.copy()
        frame["PhotoPath"] = [change.relative_path, ""]
        ExcelService().save(frame, workbook)
        reopened = ExcelService().open_workbook(workbook)
        restarted = PhotoService(self.root)
        self.assertEqual(reopened.loc[0, "PhotoPath"], change.relative_path)
        self.assertTrue(restarted.resolve_existing(reopened.loc[0, "PhotoPath"]).exists())

    def test_replacing_and_removing_an_image_archives_then_finalizes_old_files(self) -> None:
        """Replace a photo safely and clear it without leaving an old managed file behind."""
        first = self.service.stage_replacement(self.source, "EX001")
        self.service.finalize(first)
        replacement_source = self.root / "replacement.png"
        Image.new("RGB", (60, 60), "green").save(replacement_source, "PNG")
        replacement = self.service.stage_replacement(replacement_source, "EX001", first.relative_path)
        self.assertTrue(replacement.archived_paths)
        self.assertTrue(self.root.joinpath(replacement.relative_path).exists())
        self.service.finalize(replacement)
        self.assertFalse(self.root.joinpath(first.relative_path).exists())
        removal = self.service.stage_removal(replacement.relative_path)
        self.service.finalize(removal)
        self.assertFalse(self.root.joinpath(replacement.relative_path).exists())

    def test_missing_invalid_and_duplicate_id_inputs_are_rejected(self) -> None:
        """Return friendly errors for invalid image sources, missing files, and ambiguous IDs."""
        with self.assertRaisesRegex(PhotoServiceError, "no longer exists"):
            self.service.stage_replacement(self.root / "missing.jpg", "EX001")
        invalid = self.root / "not-image.jpg"
        invalid.write_text("not an image", encoding="utf-8")
        with self.assertRaisesRegex(PhotoServiceError, "not a valid"):
            self.service.stage_replacement(invalid, "EX001")
        duplicated = pd.DataFrame({"Army Number": ["EX001", "EX001"]})
        with self.assertRaisesRegex(PhotoServiceError, "duplicated"):
            self.service.resolve_record_id(duplicated, 0)
        with self.assertRaisesRegex(PhotoServiceError, "missing"):
            self.service.resolve_existing("data/photos/no-file.jpg")


if __name__ == "__main__":
    unittest.main()
