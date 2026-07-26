"""End-to-end service smoke tests for the existing local Excel workflow."""

import shutil
import tempfile
import unittest
from pathlib import Path

from services.excel_service import ExcelService
from models.workbook_state import WorkbookState
from utils.record_validation import RecordValidator


class BaselineExcelWorkflowTests(unittest.TestCase):
    """Verify the supported local workflow without requiring a Qt display."""

    def setUp(self) -> None:
        """Copy the shipped sample workbook into an isolated writable location."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.workbook_path = self.root / "employees.xlsx"
        source = Path(__file__).resolve().parents[1] / "sample.xlsx"
        shutil.copy2(source, self.workbook_path)
        self.engine = ExcelService()

    def tearDown(self) -> None:
        """Remove the temporary workbook and generated exports/backups."""
        self._temporary_directory.cleanup()

    def test_open_search_add_edit_delete_save_and_export(self) -> None:
        """Exercise the main record lifecycle against a real .xlsx workbook."""
        # This covers the same service operations used by the main window, without UI automation.
        frame = self.engine.open_workbook(self.workbook_path)
        self.assertEqual(list(frame.columns), [
            "Employee ID", "Name", "Department", "Email", "Start Date", "Status", "Salary",
        ])

        state = WorkbookState()
        state.set_frame(frame)
        state.search("operations", self.engine.search_all_columns)
        self.assertIn("EMP-001", state.filtered_frame["Employee ID"].tolist())

        state.set_frame(frame)
        added = state.frame.iloc[0].to_dict()
        added.update({
            "Employee ID": "EMP-BASELINE",
            "Name": "Baseline User",
            "Email": "baseline.user@example.com",
        })
        self.assertIsNone(RecordValidator.validate(state.frame, added))
        state.add_record(added)
        self.engine.save(state.frame, self.workbook_path)
        after_add = self.engine.open_workbook(self.workbook_path)
        self.assertIn("EMP-BASELINE", after_add["Employee ID"].tolist())

        state.set_frame(after_add)
        record_index = state.frame.index[state.frame["Employee ID"] == "EMP-BASELINE"][0]
        edited = state.frame.loc[record_index].to_dict()
        edited["Name"] = "Baseline User Edited"
        self.assertIsNone(RecordValidator.validate(state.frame, edited, exclude_index=record_index))
        state.update_record(record_index, edited)
        self.engine.save(state.frame, self.workbook_path)
        after_edit = self.engine.open_workbook(self.workbook_path)
        self.assertEqual(after_edit.loc[after_edit["Employee ID"] == "EMP-BASELINE", "Name"].iloc[0], "Baseline User Edited")

        state.set_frame(after_edit)
        record_index = state.frame.index[state.frame["Employee ID"] == "EMP-BASELINE"][0]
        state.delete_record(record_index)
        self.engine.save(state.frame, self.workbook_path)
        after_delete = self.engine.open_workbook(self.workbook_path)
        self.assertNotIn("EMP-BASELINE", after_delete["Employee ID"].tolist())

        export_path = self.root / "operations_export.xlsx"
        operations = self.engine.search_all_columns(after_delete, "operations")
        self.engine.export(operations, export_path, "Operations")
        exported = ExcelService().open_workbook(export_path)
        self.assertIn("EMP-001", exported["Employee ID"].tolist())
