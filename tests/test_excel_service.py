"""Unit tests for the GUI-free pandas/openpyxl Excel engine."""

import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from services.excel_service import ExcelService, ExcelServiceError, ExportCancelledError


class ExcelServiceTests(unittest.TestCase):
    """Verify workbook reads, safe writes, backups, and style preservation."""

    def setUp(self) -> None:
        """Build an isolated formatted workbook for every engine test."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.path = self.root / "source.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Records"
        sheet.append(["ID", "Name", "Amount"])
        sheet.append([1, "Ada", 10.5])
        sheet.append([2, "Grace", 20.0])
        sheet["A1"].font = Font(bold=True, color="FFFFFF")
        sheet["A1"].fill = PatternFill("solid", fgColor="1D4ED8")
        sheet["C2"].number_format = "$#,##0.00"
        sheet.column_dimensions["B"].width = 25
        sheet.freeze_panes = "A2"
        other_sheet = workbook.create_sheet("Notes")
        other_sheet["A1"] = "Keep this worksheet"
        workbook.save(self.path)

    def tearDown(self) -> None:
        """Delete temporary test workbooks."""
        self._temporary_directory.cleanup()

    def test_open_returns_dataframe_with_original_column_names(self) -> None:
        """Read the selected worksheet to a DataFrame without modifying headers."""
        # Exact header text remains available to data-management clients.
        engine = ExcelService()
        frame = engine.open_workbook(self.path)
        self.assertEqual(list(frame.columns), ["ID", "Name", "Amount"])
        self.assertEqual(len(frame), 2)
        self.assertEqual(engine.workbook_info.sheet_name, "Records")

    def test_save_preserves_formatting_other_sheets_and_creates_backup(self) -> None:
        """Update data while preserving workbook styling and unrelated worksheets."""
        # Saving must not replace the workbook with a plain pandas-generated file.
        engine = ExcelService()
        frame = engine.open_workbook(self.path)
        frame.loc[0, "Amount"] = 99.25
        engine.save(frame)
        backup_files = list((self.root / "backups").glob("source_*.xlsx"))
        saved = load_workbook(self.path)
        sheet = saved["Records"]
        self.assertEqual(len(backup_files), 1)
        self.assertTrue(sheet["A1"].font.bold)
        self.assertEqual(sheet["A1"].fill.fgColor.rgb, "001D4ED8")
        self.assertEqual(sheet["C2"].number_format, "$#,##0.00")
        self.assertEqual(sheet.column_dimensions["B"].width, 25)
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(saved["Notes"]["A1"].value, "Keep this worksheet")
        self.assertEqual(sheet["C2"].value, 99.25)
        saved.close()

    def test_save_as_copies_source_formatting(self) -> None:
        """Save As retains formatting from the workbook originally opened."""
        # A new destination starts as a formatted copy of the source workbook.
        engine = ExcelService()
        frame = engine.open_workbook(self.path)
        destination = self.root / "copy.xlsx"
        engine.save_as(frame, destination)
        copied = load_workbook(destination)
        self.assertTrue(copied["Records"]["A1"].font.bold)
        self.assertEqual(copied["Notes"]["A1"].value, "Keep this worksheet")
        copied.close()

    def test_large_dataframe_round_trip(self) -> None:
        """Write and reload ten thousand records without data loss."""
        # The engine streams cell values and avoids per-row DataFrame concatenation.
        frame = pd.DataFrame({"ID": range(10_000), "Value": [f"row-{item}" for item in range(10_000)]})
        destination = self.root / "large.xlsx"
        engine = ExcelService()
        engine.save_as(frame, destination, "Data")
        reloaded = engine.open_workbook(destination, "Data")
        self.assertEqual(len(reloaded), 10_000)
        self.assertEqual(reloaded.iloc[-1]["Value"], "row-9999")

    def test_invalid_file_extension_is_rejected(self) -> None:
        """Reject non-xlsx paths before attempting workbook operations."""
        # The engine deliberately supports a single modern Excel format.
        with self.assertRaises(ExcelServiceError):
            ExcelService().open_workbook(self.root / "not_excel.csv")

    def test_corrupted_workbook_and_locked_file_return_friendly_errors(self) -> None:
        """Translate common corruption and Excel-lock failures instead of leaking backend exceptions."""
        corrupted = self.root / "corrupted.xlsx"
        corrupted.write_bytes(b"not a workbook")
        with self.assertRaisesRegex(ExcelServiceError, "invalid, corrupted"):
            ExcelService().open_workbook(corrupted)
        with patch("services.excel_service.load_workbook", side_effect=PermissionError):
            with self.assertRaisesRegex(ExcelServiceError, "Close it in Excel"):
                ExcelService().open_workbook(self.path)

    def test_empty_or_styled_only_sheet_returns_empty_dataframe(self) -> None:
        """Avoid phantom columns when a worksheet has formatting but no header values."""
        # Empty Excel templates should open safely without inventing an unnamed field.
        path = self.root / "empty.xlsx"
        workbook = Workbook()
        workbook.active["Z1"].fill = PatternFill("solid", fgColor="1D4ED8")
        workbook.save(path)
        frame = ExcelService().open_workbook(path)
        self.assertTrue(frame.empty)
        self.assertEqual(len(frame.columns), 0)

    def test_grouped_headers_are_flattened_and_preserved_on_save(self) -> None:
        """Read a merged two-row header as editable fields without destroying its layout."""
        # Group names make repeated child labels such as Date of Birth unambiguous in the UI.
        path = self.root / "grouped.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Personnel"
        sheet.merge_cells("A1:F1")
        sheet["A1"] = "DETAILS OF JCOs/ORs"
        sheet.merge_cells("A3:A4")
        sheet.merge_cells("B3:C3")
        sheet.merge_cells("D3:E3")
        sheet.merge_cells("F3:F4")
        sheet["A3"] = "S No"
        sheet["B3"] = "Details of NOK"
        sheet["D3"] = "Details of Children"
        sheet["F3"] = "Home Address"
        sheet["B4"] = "Name with relationship"
        sheet["C4"] = "Contact No"
        sheet["D4"] = "Name"
        sheet["E4"] = "Date of Birth"
        sheet.append([1, "Meera Sharma (Wife)", "9000000101", "Ishaan Sharma", "2020-04-14", "Example Road"])
        workbook.save(path)
        workbook.close()

        engine = ExcelService()
        frame = engine.open_workbook(path)
        self.assertEqual(list(frame.columns), [
            "S No", "Details of NOK - Name with relationship", "Details of NOK - Contact No",
            "Details of Children - Name", "Details of Children - Date of Birth", "Home Address",
        ])
        self.assertEqual(frame.iloc[0]["Details of NOK - Contact No"], "9000000101")
        frame.loc[0, "Home Address"] = "Updated Address"
        engine.save(frame)

        saved = load_workbook(path)
        sheet = saved["Personnel"]
        self.assertEqual(sheet["B3"].value, "Details of NOK")
        self.assertEqual(sheet["B4"].value, "Name with relationship")
        self.assertEqual(sheet["F5"].value, "Updated Address")
        self.assertIn("B3:C3", {str(merged) for merged in sheet.merged_cells.ranges})
        saved.close()

    def test_grouped_headers_preserve_new_photo_path_column_on_reopen(self) -> None:
        """Append PhotoPath as a standalone child header without breaking grouped worksheet layout."""
        path = self.root / "grouped-photo.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.merge_cells("A1:C1")
        sheet["A1"] = "Personnel"
        sheet.merge_cells("A3:A4")
        sheet.merge_cells("B3:C3")
        sheet["A3"] = "Army Number"
        sheet["B3"] = "Personal"
        sheet["B4"] = "Name"
        sheet["C4"] = "Rank"
        sheet.append(["EX001", "Ada", "Hav"])
        workbook.save(path)
        workbook.close()

        engine = ExcelService()
        frame = engine.open_workbook(path)
        frame["PhotoPath"] = "data/photos/EX001.jpg"
        engine.save(frame)
        reopened = ExcelService().open_workbook(path)

        self.assertEqual(reopened.loc[0, "PhotoPath"], "data/photos/EX001.jpg")
        saved = load_workbook(path)
        self.assertEqual(saved.active["D4"].value, "PhotoPath")
        self.assertIn("B3:C3", {str(merged) for merged in saved.active.merged_cells.ranges})
        saved.close()

    def test_all_column_search_is_case_insensitive_and_supports_partial_matches(self) -> None:
        """Find partial text in any column without requiring column selection."""
        # A user can search IDs, names, numeric values, or any other visible field.
        frame = pd.DataFrame({"ID": ["EMP-010", "EMP-020"], "Name": ["Ada Lovelace", "Grace Hopper"], "Team": ["Analytics", "Platform"]})
        results = ExcelService.search_all_columns(frame, "lov")
        self.assertEqual(results.index.tolist(), [0])
        self.assertEqual(ExcelService.search_all_columns(frame, "platform").index.tolist(), [1])
        self.assertEqual(ExcelService.search_all_columns(frame, "emp-0").index.tolist(), [0, 1])

    def test_all_column_search_remains_fast_for_ten_thousand_rows(self) -> None:
        """Search ten thousand records quickly enough for debounced live search."""
        # The vectorized engine should finish well below a typical UI debounce interval budget.
        frame = pd.DataFrame({"ID": [f"EMP-{item:05d}" for item in range(10_000)], "Description": [f"Employee record {item}" for item in range(10_000)]})
        started = time.perf_counter()
        results = ExcelService.search_all_columns(frame, "record 9876")
        elapsed = time.perf_counter() - started
        self.assertEqual(results.iloc[0]["ID"], "EMP-09876")
        self.assertLess(elapsed, 2.0)

    def test_export_preserves_dataframe_headers_column_order_and_reports_progress(self) -> None:
        """Export a standalone workbook with DataFrame columns in their exact order."""
        # Filtered and full exports share this engine method and must retain visible schema.
        frame = pd.DataFrame({"Third": [3, 4], "First": [1, 2], "Second": ["A", "B"]})
        destination = self.root / "export.xlsx"
        updates: list[tuple[int, int]] = []
        ExcelService().export(frame, destination, progress_callback=lambda completed, total: updates.append((completed, total)))
        workbook = load_workbook(destination, read_only=True)
        worksheet = workbook["Export"]
        self.assertEqual([cell.value for cell in worksheet[1]], ["Third", "First", "Second"])
        self.assertEqual([cell.value for cell in worksheet[2]], [3, 1, "A"])
        self.assertIn((0, 2), updates)
        self.assertEqual(updates[-1], (2, 2))
        workbook.close()

    def test_export_honors_progress_cancellation_without_creating_a_file(self) -> None:
        """Stop an export before save when the progress caller cancels it."""
        # Cancellation leaves no partial .xlsx artifact behind.
        destination = self.root / "cancelled.xlsx"
        with self.assertRaises(ExportCancelledError):
            ExcelService().export(pd.DataFrame({"ID": range(200)}), destination, progress_callback=lambda *_: False)
        self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main()
