"""GUI-free pandas and openpyxl engine for safe .xlsx workbook operations."""

from copy import copy
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import shutil
from zipfile import BadZipFile

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries


class ExcelServiceError(Exception):
    """Raised when an Excel operation cannot be completed safely."""


class ExportCancelledError(ExcelServiceError):
    """Raised when a caller cancels an in-progress Excel export."""


@dataclass(frozen=True, slots=True)
class WorkbookInfo:
    """Identifies an opened workbook and active worksheet without storing GUI state."""

    path: Path
    sheet_name: str
    sheet_names: tuple[str, ...]
    data_start_row: int = 2
    uses_grouped_headers: bool = False


class ExcelService:
    """Read and save .xlsx worksheets as pandas DataFrames with style preservation."""

    def __init__(self) -> None:
        """Initialize a reusable engine with no open workbook context."""
        self._workbook_info: WorkbookInfo | None = None

    @property
    def workbook_info(self) -> WorkbookInfo | None:
        """Return metadata for the workbook most recently opened by this engine."""
        # Metadata lets callers expose sheet names without coupling this service to a UI.
        return self._workbook_info

    def open_workbook(self, path: str | Path, sheet_name: str | int = 0) -> pd.DataFrame:
        """Open an .xlsx worksheet and return its data as a pandas DataFrame."""
        # Read headers separately so pandas cannot rename labels or lose merged header groups.
        file_path = self._validate_source(path)
        try:
            workbook = load_workbook(file_path, read_only=False, data_only=False)
            try:
                selected_name = self._resolve_sheet_name(workbook.sheetnames, sheet_name)
                if selected_name == "FieldDefinitions" and len(workbook.sheetnames) > 1 and sheet_name == 0:
                    selected_name = next(name for name in workbook.sheetnames if name != "FieldDefinitions")
                worksheet = workbook[selected_name]
                grouped_header_row = self._find_grouped_header_row(worksheet)
                if grouped_header_row is None:
                    headers = self._trim_trailing_blanks([cell.value for cell in worksheet[1]])
                    data_start_row = 2
                else:
                    headers = self._grouped_headers(worksheet, grouped_header_row)
                    data_start_row = grouped_header_row + 2
                sheet_names = tuple(workbook.sheetnames)
            finally:
                workbook.close()
            if not headers or not any(header not in (None, "") for header in headers):
                frame = pd.DataFrame()
            else:
                frame = pd.read_excel(file_path, sheet_name=selected_name, header=None, skiprows=data_start_row - 1,
                                      dtype=object, keep_default_na=False, engine="openpyxl")
                frame.columns = pd.Index(headers, dtype=object)
            self._workbook_info = WorkbookInfo(file_path, selected_name, sheet_names, data_start_row, grouped_header_row is not None)
            return frame
        except PermissionError as error:
            raise ExcelServiceError("Excel cannot access this file. Close it in Excel and try again.") from error
        except (BadZipFile, KeyError, OSError, ValueError) as error:
            raise ExcelServiceError("This workbook is invalid, corrupted, or cannot be read.") from error

    def read_dataframe(self, path: str | Path, sheet_name: str | int = 0) -> pd.DataFrame:
        """Return a DataFrame from an .xlsx worksheet without requiring GUI code."""
        # This explicit alias keeps DataFrame-oriented use sites self-documenting.
        return self.open_workbook(path, sheet_name)

    def load(self, path: str | Path, sheet_name: str | int = 0) -> tuple[pd.DataFrame, list[str], str]:
        """Return data plus workbook metadata for compatibility with existing callers."""
        # New engine users should prefer open_workbook(), which directly returns a DataFrame.
        frame = self.open_workbook(path, sheet_name)
        assert self._workbook_info is not None
        return frame, list(self._workbook_info.sheet_names), self._workbook_info.sheet_name

    def save(self, frame: pd.DataFrame, path: str | Path | None = None, sheet_name: str | None = None,
             field_definitions: pd.DataFrame | None = None) -> Path:
        """Save a DataFrame and automatically create a backup before overwriting."""
        # Preserve the opened workbook when possible; otherwise create a clean workbook.
        destination = Path(path) if path is not None else self._default_destination()
        self._validate_destination(destination)
        selected_name = sheet_name or (self._workbook_info.sheet_name if self._workbook_info else "Sheet1")
        if destination.exists():
            self.create_backup(destination)
        elif self._workbook_info and self._workbook_info.path.exists():
            try:
                shutil.copy2(self._workbook_info.path, destination)
            except OSError as error:
                raise ExcelServiceError("The original workbook could not be copied for Save As.") from error
        try:
            workbook = load_workbook(destination) if destination.exists() else Workbook()
            worksheet = self._get_or_create_sheet(workbook, selected_name)
            layout = self._workbook_info if self._workbook_info and self._workbook_info.sheet_name == worksheet.title else None
            self._write_frame(worksheet, frame, data_start_row=layout.data_start_row if layout else 2,
                              preserve_headers=bool(layout and layout.uses_grouped_headers))
            if field_definitions is not None:
                self._write_field_definitions(workbook, field_definitions)
            workbook.save(destination)
            self._workbook_info = WorkbookInfo(destination, worksheet.title, tuple(workbook.sheetnames),
                                               layout.data_start_row if layout else 2,
                                               bool(layout and layout.uses_grouped_headers))
            return destination
        except PermissionError as error:
            raise ExcelServiceError("The workbook is locked or you do not have permission to save it.") from error
        except (BadZipFile, OSError, ValueError) as error:
            raise ExcelServiceError("The workbook could not be saved. Check disk space and file permissions.") from error

    def save_as(self, frame: pd.DataFrame, destination: str | Path, sheet_name: str | None = None,
                field_definitions: pd.DataFrame | None = None) -> Path:
        """Save the DataFrame under a new .xlsx filename, retaining source formatting when available."""
        # save() copies the previously opened workbook before applying changed cell values.
        return self.save(frame, destination, sheet_name, field_definitions)

    def export(self, frame: pd.DataFrame, path: str | Path, sheet_name: str = "Export",
               progress_callback: Callable[[int, int], bool | None] | None = None) -> Path:
        """Export a DataFrame to a fresh .xlsx file without source workbook context."""
        # Export intentionally writes a standalone workbook and does not alter engine context.
        destination = Path(path)
        self._validate_destination(destination)
        if destination.exists():
            raise ExcelServiceError("Choose a new export filename to avoid overwriting an existing workbook.")
        try:
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = self._clean_sheet_name(sheet_name)
            self._write_frame(worksheet, frame, progress_callback)
            workbook.save(destination)
            self._report_progress(progress_callback, len(frame), len(frame))
            return destination
        except ExportCancelledError:
            with suppress(OSError):
                destination.unlink(missing_ok=True)
            raise
        except PermissionError as error:
            raise ExcelServiceError("You do not have permission to export to that location.") from error
        except OSError as error:
            raise ExcelServiceError("The export could not be completed.") from error

    def create_backup(self, path: str | Path) -> Path:
        """Copy a workbook to a timestamped backup before an overwrite."""
        # Backups sit beside their workbook so they travel with the user's documents.
        source = Path(path)
        backup_directory = source.parent / "backups"
        backup_directory.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup = backup_directory / f"{source.stem}_{timestamp}{source.suffix}"
        try:
            shutil.copy2(source, backup)
            return backup
        except OSError as error:
            raise ExcelServiceError("A backup could not be created, so the workbook was not overwritten.") from error

    @staticmethod
    def search_all_columns(frame: pd.DataFrame, query: str) -> pd.DataFrame:
        """Return rows with a case-insensitive partial match in any column."""
        # One vectorized contains operation per column is responsive for 10,000+ rows.
        phrase = query.strip()
        if not phrase or frame.empty:
            return frame.copy()
        matches = pd.Series(False, index=frame.index)
        for column in frame.columns:
            matches |= frame[column].astype(str).str.contains(phrase, case=False, na=False, regex=False)
        return frame.loc[matches].copy()

    def _default_destination(self) -> Path:
        """Return the opened workbook path or raise when no destination is available."""
        # A caller must use Save As before saving data that was never opened from disk.
        if not self._workbook_info:
            raise ExcelServiceError("No workbook is open. Provide a Save As destination.")
        return self._workbook_info.path

    @staticmethod
    def _validate_source(path: str | Path) -> Path:
        """Validate that a readable source path names an .xlsx workbook."""
        # Reject unsupported file types before invoking Excel libraries.
        file_path = Path(path)
        if not file_path.exists():
            raise ExcelServiceError("The selected Excel file no longer exists.")
        if file_path.suffix.casefold() != ".xlsx":
            raise ExcelServiceError("Please select an Excel workbook (.xlsx).")
        return file_path

    @staticmethod
    def _validate_destination(path: Path) -> None:
        """Validate an .xlsx output destination."""
        # The project intentionally supports the single modern Excel format only.
        if path.suffix.casefold() != ".xlsx":
            raise ExcelServiceError("The file name must end with .xlsx.")

    @staticmethod
    def _resolve_sheet_name(sheet_names: list[str], sheet_name: str | int) -> str:
        """Resolve a sheet index or name and validate it against the workbook."""
        # Index and name inputs make the engine convenient for both code and UI clients.
        try:
            selected = sheet_names[sheet_name] if isinstance(sheet_name, int) else sheet_name
        except IndexError as error:
            raise ExcelServiceError("The selected worksheet does not exist.") from error
        if selected not in sheet_names:
            raise ExcelServiceError("The selected worksheet does not exist.")
        return selected

    def _get_or_create_sheet(self, workbook, sheet_name: str):
        """Get a selected worksheet or create it with a valid Excel title."""
        # Preserve all unrelated sheets and their formatting in existing workbooks.
        clean_name = self._clean_sheet_name(sheet_name)
        if clean_name in workbook.sheetnames:
            return workbook[clean_name]
        if workbook.sheetnames == ["Sheet"] and workbook["Sheet"].max_row == 1 and workbook["Sheet"]["A1"].value is None:
            worksheet = workbook["Sheet"]
            worksheet.title = clean_name
            return worksheet
        return workbook.create_sheet(clean_name)

    @staticmethod
    def _clean_sheet_name(sheet_name: str) -> str:
        """Return a safe, non-empty Excel worksheet title."""
        # Excel caps sheet titles at 31 characters.
        return (sheet_name or "Sheet1")[:31]

    def _write_frame(self, worksheet, frame: pd.DataFrame,
                     progress_callback: Callable[[int, int], bool | None] | None = None,
                     data_start_row: int = 2, preserve_headers: bool = False) -> None:
        """Write values while retaining existing cell styles and worksheet features."""
        # Clear only values in the previous data extent; styles, widths, panes, and filters remain.
        frame = frame.copy()
        row_count, column_count = len(frame.index), len(frame.columns)
        self._report_progress(progress_callback, 0, row_count)
        old_rows, old_columns = self._data_extent(worksheet, data_start_row)
        required_rows = row_count + data_start_row - 1
        clear_rows, clear_columns = max(old_rows, required_rows), max(old_columns, column_count)
        for row in worksheet.iter_rows(min_row=data_start_row, max_row=clear_rows, min_col=1, max_col=clear_columns):
            for cell in row:
                cell.value = None
        self._extend_styles(worksheet, old_rows, old_columns, required_rows, column_count, data_start_row)
        if not preserve_headers:
            for column_index, column_name in enumerate(frame.columns, start=1):
                worksheet.cell(1, column_index).value = self._excel_value(column_name)
        elif column_count > old_columns:
            self._write_grouped_added_headers(worksheet, frame.columns, old_columns, data_start_row)
        for row_offset, values in enumerate(frame.itertuples(index=False, name=None), start=data_start_row):
            for column_index, value in enumerate(values, start=1):
                worksheet.cell(row_offset, column_index).value = self._excel_value(value)
            completed = row_offset - data_start_row + 1
            if completed % 100 == 0 or completed == row_count:
                self._report_progress(progress_callback, completed, row_count)
        if not preserve_headers:
            self._resize_table_ranges(worksheet, row_count + 1, column_count)

    def _write_field_definitions(self, workbook, frame: pd.DataFrame) -> None:
        """Write the managed FieldDefinitions worksheet without changing the active Records worksheet."""
        # This sheet stores field metadata separately so arbitrary Records headers never become UI controls.
        worksheet = self._get_or_create_sheet(workbook, "FieldDefinitions")
        self._write_frame(worksheet, frame, data_start_row=2, preserve_headers=False)

    @staticmethod
    def _report_progress(callback: Callable[[int, int], bool | None] | None, completed: int, total: int) -> None:
        """Notify an optional caller of export progress and honor cancellation."""
        # This engine callback is GUI-free; a UI may process events or update a dialog.
        if callback is not None and callback(completed, total) is False:
            raise ExportCancelledError("Export cancelled.")

    @staticmethod
    def _write_grouped_added_headers(worksheet, columns, old_columns: int, data_start_row: int) -> None:
        """Append headers for new fields to the child row of an existing grouped-header worksheet."""
        # Leaving the parent cell blank makes a new field such as PhotoPath a standalone flattened header on reopen.
        header_row = data_start_row - 1
        for column_index in range(old_columns + 1, len(columns) + 1):
            cell = worksheet.cell(header_row, column_index)
            cell.value = ExcelService._excel_value(columns[column_index - 1])
            if old_columns:
                source = worksheet.cell(header_row, old_columns)
                cell._style = copy(source._style)
                cell.number_format = source.number_format

    @staticmethod
    def _extend_styles(worksheet, old_rows: int, old_columns: int, required_rows: int, required_columns: int,
                       data_start_row: int = 2) -> None:
        """Copy nearby formatting to new rows or columns without changing existing styles."""
        # Data rows inherit the final existing data-row style, preserving familiar formatting on additions.
        template_row = old_rows if old_rows >= data_start_row else None
        first_style_row = 1 if data_start_row == 2 else data_start_row
        for row in range(first_style_row, required_rows + 1):
            for column in range(1, required_columns + 1):
                if row <= old_rows and column <= old_columns:
                    continue
                source_row = 1 if row == 1 else template_row
                source_column = min(column, old_columns) if old_columns else None
                if source_row and source_column:
                    worksheet.cell(row, column)._style = copy(worksheet.cell(source_row, source_column)._style)
                    worksheet.cell(row, column).number_format = worksheet.cell(source_row, source_column).number_format

    @staticmethod
    def _data_extent(worksheet, data_start_row: int = 2) -> tuple[int, int]:
        """Return the primary table dimensions without including unrelated sheet content."""
        # An A1-anchored Excel Table is an unambiguous boundary for managed DataFrame data.
        for table in worksheet.tables.values():
            minimum_column, minimum_row, maximum_column, maximum_row = range_boundaries(table.ref)
            if minimum_column == 1 and minimum_row == data_start_row - 1:
                return maximum_row, maximum_column
        return worksheet.max_row, worksheet.max_column

    @staticmethod
    def _trim_trailing_blanks(values: list[object]) -> list[object]:
        """Remove only empty cells to the right of a header sequence."""
        # Interior blanks remain detectable so ambiguous spreadsheets are never silently remapped.
        while values and values[-1] in (None, ""):
            values.pop()
        return values

    @staticmethod
    def _find_grouped_header_row(worksheet) -> int | None:
        """Find a two-row header whose first row contains merged column groups."""
        # A title merged across the page has one value; a real grouped header has multiple labels.
        horizontal_groups = {
            merged.min_row for merged in worksheet.merged_cells.ranges
            if merged.max_row == merged.min_row and merged.max_col > merged.min_col
        }
        for row_number in sorted(horizontal_groups):
            labels = [cell.value for cell in worksheet[row_number] if cell.value not in (None, "")]
            if len(labels) >= 2 and row_number < worksheet.max_row:
                return row_number
        return None

    @classmethod
    def _grouped_headers(cls, worksheet, header_row: int) -> list[str]:
        """Flatten a merged parent/sub-header pair into unique DataFrame column names."""
        # For example, "Details of NOK" plus "Contact No" becomes "Details of NOK - Contact No".
        last_column = max(
            (cell.column for row in (header_row, header_row + 1) for cell in worksheet[row] if cell.value not in (None, "")),
            default=0,
        )
        headers: list[str] = []
        used_names: set[str] = set()
        for column in range(1, last_column + 1):
            parent = cls._merged_cell_value(worksheet, header_row, column)
            child = cls._merged_cell_value(worksheet, header_row + 1, column)
            parent_text = "" if parent in (None, "") else str(parent).strip()
            child_text = "" if child in (None, "") else str(child).strip()
            base_name = f"{parent_text} - {child_text}" if parent_text and child_text and parent_text != child_text else parent_text or child_text
            if not base_name:
                base_name = f"Column {column}"
            unique_name = base_name
            duplicate_number = 2
            while unique_name in used_names:
                unique_name = f"{base_name} ({duplicate_number})"
                duplicate_number += 1
            used_names.add(unique_name)
            headers.append(unique_name)
        return headers

    @staticmethod
    def _merged_cell_value(worksheet, row: int, column: int):
        """Return a cell value, resolving merged cells to their top-left value."""
        # openpyxl exposes blank MergedCell placeholders, so resolve them before reading labels.
        for merged in worksheet.merged_cells.ranges:
            if merged.min_row <= row <= merged.max_row and merged.min_col <= column <= merged.max_col:
                return worksheet.cell(merged.min_row, merged.min_col).value
        return worksheet.cell(row, column).value

    @staticmethod
    def _resize_table_ranges(worksheet, row_count: int, column_count: int) -> None:
        """Resize tables anchored at A1 so Excel filters and styles follow the DataFrame."""
        # Restrict changes to tables that describe the worksheet's primary data region.
        if not row_count or not column_count:
            return
        new_ref = f"A1:{get_column_letter(column_count)}{row_count}"
        for table in worksheet.tables.values():
            if table.ref.startswith("A1:"):
                table.ref = new_ref

    @staticmethod
    def _excel_value(value):
        """Convert pandas and NumPy scalars to values accepted by openpyxl."""
        # Blank DataFrame values become blank Excel cells rather than text representations of NaN.
        if value is None or (not isinstance(value, (list, tuple, dict)) and pd.isna(value)):
            return None
        if isinstance(value, pd.Timestamp):
            return value.to_pydatetime()
        if hasattr(value, "item"):
            try:
                return value.item()
            except ValueError:
                return value
        return value
