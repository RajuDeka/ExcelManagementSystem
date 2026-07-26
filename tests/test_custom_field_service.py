"""Tests for workbook-backed custom field definitions and stable custom values."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from models.workbook_state import WorkbookState
from services.custom_field_service import CustomFieldError, CustomFieldService
from services.excel_service import ExcelService


class CustomFieldServiceTests(unittest.TestCase):
    """Verify controlled custom field definitions do not disconnect Records values."""

    def setUp(self) -> None:
        """Create a new service and one valid custom definition fixture."""
        self.service = CustomFieldService()
        self.definition = self.service.create_definition([], {
            "FieldName": "MedicalCategory", "DisplayLabel": "Medical Category", "DataType": "Choice list",
            "Section": "Medical", "DisplayOrder": 2, "Required": True, "Active": True,
            "EditableByEditor": True, "Choices": "A | B | C",
        }, "admin")

    def test_old_workbook_migrates_definitions_and_preserves_value_after_rename(self) -> None:
        """Create FieldDefinitions and a stable Records column without changing older record columns."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.xlsx"
            original = pd.DataFrame({"Army Number": ["EX001"], "Name": ["Ada"]})
            ExcelService().save(original, path)
            state = WorkbookState()
            engine = ExcelService()
            state.set_frame(engine.open_workbook(path))
            self.assertTrue(state.ensure_columns(self.service.storage_columns([self.definition])))
            self.assertEqual(state.frame.columns.tolist()[:2], ["Army Number", "Name"])
            state.frame.loc[0, self.definition.storage_column] = "B"
            engine.save(state.frame, path, field_definitions=self.service.definitions_frame([self.definition]))

            loaded = self.service.load_definitions(path)
            self.assertEqual(loaded[0].field_id, self.definition.field_id)
            stored = ExcelService().open_workbook(path)
            self.assertEqual(stored.loc[0, self.definition.storage_column], "B")
            self.assertEqual(ExcelService.search_all_columns(stored, "B").index.tolist(), [0])
            exported = Path(directory) / "custom-field-export.xlsx"
            ExcelService().export(stored, exported)
            self.assertEqual(ExcelService().open_workbook(exported).loc[0, self.definition.storage_column], "B")
            renamed = self.service.update_definition(loaded, loaded[0], {
                "FieldName": "MedicalStatus", "DisplayLabel": "Medical Status", "DataType": "Choice list",
                "Section": "Medical", "DisplayOrder": 0, "Required": True, "Active": True,
                "EditableByEditor": True, "Choices": "A | B | C",
            })
            engine.save(ExcelService().open_workbook(path), path, field_definitions=self.service.definitions_frame([renamed]))
            reopened = ExcelService().open_workbook(path)
            self.assertEqual(reopened.loc[0, renamed.storage_column], "B")
            self.assertEqual(renamed.storage_column, self.definition.storage_column)
            self.assertEqual(self.service.load_definitions(path)[0].display_label, "Medical Status")

    def test_validation_rejects_unsafe_duplicate_and_invalid_typed_values(self) -> None:
        """Reject unsafe Excel identifiers and enforce Choice, integer, decimal, date, and boolean values."""
        with self.assertRaisesRegex(CustomFieldError, "letters, numbers"):
            self.service.create_definition([], {"FieldName": "Bad Name", "DisplayLabel": "Bad", "DataType": "Integer"}, "admin")
        with self.assertRaisesRegex(CustomFieldError, "already exists"):
            self.service.create_definition([self.definition], {
                "FieldName": "medicalcategory", "DisplayLabel": "Duplicate", "DataType": "Single-line text",
            }, "admin")
        self.assertIsNotNone(self.service.validate_value(self.definition, "Z"))
        self.assertIsNone(self.service.validate_value(self.definition, "A"))
        integer = self.service.create_definition([], {"FieldName": "Years", "DisplayLabel": "Years", "DataType": "Integer"}, "admin")
        decimal = self.service.create_definition([], {"FieldName": "Score", "DisplayLabel": "Score", "DataType": "Decimal"}, "admin")
        date = self.service.create_definition([], {"FieldName": "ReviewDate", "DisplayLabel": "Review Date", "DataType": "Date"}, "admin")
        boolean = self.service.create_definition([], {"FieldName": "Cleared", "DisplayLabel": "Cleared", "DataType": "Boolean"}, "admin")
        self.assertIsNotNone(self.service.validate_value(integer, "1.5"))
        self.assertIsNone(self.service.validate_value(decimal, "1.5"))
        self.assertIsNotNone(self.service.validate_value(date, "31/01/2026"))
        self.assertIsNone(self.service.validate_value(date, "2026-01-31"))
        self.assertIsNotNone(self.service.validate_value(boolean, "yes"))

    def test_missing_definition_sheet_and_soft_delete_value_detection_are_safe(self) -> None:
        """Treat older workbooks as empty schemas and detect when a deletion must be soft."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.xlsx"
            ExcelService().save(pd.DataFrame({"ID": [1]}), path)
            self.assertEqual(self.service.load_definitions(path), [])
        frame = pd.DataFrame({self.definition.storage_column: ["", "A"]})
        self.assertTrue(self.service.has_values(frame, self.definition))


if __name__ == "__main__":
    unittest.main()
