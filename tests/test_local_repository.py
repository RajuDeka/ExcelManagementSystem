"""Integration tests for the Excel-backed repository used by the desktop UI."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd
from PIL import Image

from models.user import UserRole
from repositories.local_repository import LocalRepository
from services.auth_service import AuthService
from services.excel_service import ExcelService
from services.settings_service import SettingsService


class LocalRepositoryTests(unittest.TestCase):
    """Prove the repository preserves the existing local workflow behind one contract."""

    def setUp(self) -> None:
        """Create an isolated application data directory and source workbook."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.workbook = self.root / "records.xlsx"
        ExcelService().save_as(pd.DataFrame([
            {"Employee ID": "EMP-001", "Name": "Ada", "Department": "Operations"},
            {"Employee ID": "EMP-002", "Name": "Grace", "Department": "Engineering"},
        ]), self.workbook, "Records")
        self.settings = SettingsService(self.root / "config.json").load()
        self.auth = AuthService(self.root / "users.json")
        self.auth.add_user("editor", "EditorPass1", UserRole.EDITOR)
        self.repository = LocalRepository(self.auth, self.settings, self.root)

    def tearDown(self) -> None:
        """Remove the temporary workbook, configuration, exports, and backups."""
        self._temporary_directory.cleanup()

    def test_authentication_and_record_lifecycle_match_local_excel_workflow(self) -> None:
        """Open, search, add, edit, delete, save, export, and reopen through the adapter."""
        self.assertEqual(self.repository.authenticate("editor", "EditorPass1").username, "editor")
        self.assertTrue(self.repository.workbook_exists(self.workbook))
        self.assertTrue(self.repository.open_workbook(self.workbook))
        self.assertEqual(len(self.repository.list_records()), 2)
        self.assertEqual(self.repository.search_records("operations").iloc[0]["Employee ID"], "EMP-001")

        new_record = {column: "" for column in self.repository.columns}
        new_record.update({"Employee ID": "EMP-003", "Name": "Lin", "Department": "Operations"})
        version = self.repository.get_data_version()
        self.repository.create_record(new_record)
        self.assertGreater(self.repository.get_data_version(), version)

        created_index = self.repository.list_records().index[-1]
        changed = self.repository.get_record(created_index)
        changed["Name"] = "Lin Updated"
        self.repository.update_record(created_index, changed)
        self.assertEqual(self.repository.get_record(created_index)["Name"], "Lin Updated")

        export_path = self.root / "filtered.xlsx"
        self.repository.export_records(self.repository.search_records("lin updated"), export_path, "Results")
        self.assertEqual(ExcelService().open_workbook(export_path).iloc[0]["Employee ID"], "EMP-003")

        self.repository.save()
        reopened = LocalRepository(self.auth, self.settings, self.root)
        reopened.open_workbook(self.workbook)
        persisted_index = reopened.list_records().index[reopened.list_records()["Employee ID"] == "EMP-003"][0]
        self.assertEqual(reopened.get_record(persisted_index)["Name"], "Lin Updated")
        reopened.delete_record(persisted_index)
        reopened.save()
        self.assertNotIn("EMP-003", ExcelService().open_workbook(self.workbook)["Employee ID"].tolist())

    def test_custom_definition_operations_keep_stable_record_storage(self) -> None:
        """Create, rename, and soft-delete a custom field through repository methods."""
        self.repository.open_workbook(self.workbook)
        definition = self.repository.create_field_definition({
            "FieldName": "Clearance", "DisplayLabel": "Clearance", "DataType": "Choice list",
            "Section": "Service", "DisplayOrder": 1, "Choices": "Low | High",
        }, "admin")
        self.assertIn(definition.storage_column, self.repository.columns)

        record_index = self.repository.list_records().index[0]
        changed = self.repository.get_record(record_index)
        changed[definition.storage_column] = "High"
        self.repository.update_record(record_index, changed)
        renamed = self.repository.update_field_definition(definition, {"DisplayLabel": "Security Clearance"})
        self.assertEqual(renamed.storage_column, definition.storage_column)
        self.assertTrue(self.repository.delete_field_definition(renamed))
        self.assertFalse(self.repository.list_field_definitions()[0].active)

    def test_profile_photo_round_trips_without_exposing_its_filesystem_path_to_ui(self) -> None:
        """Stage a photo, save its relative reference, and retrieve its bytes after reopening."""
        self.repository.open_workbook(self.workbook)
        image_path = self.root / "source.png"
        Image.new("RGB", (40, 30), "navy").save(image_path)
        record_index = self.repository.list_records().index[0]
        photo_reference = self.repository.upload_photo(record_index, image_path)
        changed = self.repository.get_record(record_index)
        changed["PhotoPath"] = photo_reference
        self.repository.update_record(record_index, changed)
        self.assertTrue(self.repository.get_photo(record_index))
        self.repository.save()

        restarted = LocalRepository(self.auth, self.settings, self.root)
        restarted.open_workbook(self.workbook)
        self.assertEqual(restarted.get_record(record_index)["PhotoPath"], photo_reference)
        self.assertTrue(restarted.get_photo(record_index))
