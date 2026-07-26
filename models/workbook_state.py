"""In-memory workbook table state independent of the Qt user interface."""

from dataclasses import dataclass, field

import pandas as pd


@dataclass(slots=True)
class WorkbookState:
    """Owns filtering, sorting, pagination, and unsaved DataFrame history."""

    frame: pd.DataFrame = field(default_factory=pd.DataFrame)
    filtered_frame: pd.DataFrame = field(default_factory=pd.DataFrame)
    query: str = ""
    sort_column: object | None = None
    sort_ascending: bool = True
    current_page: int = 1
    page_size: int = 250
    show_all_rows: bool = False
    _undo_stack: list[pd.DataFrame] = field(default_factory=list, repr=False)

    @property
    def has_columns(self) -> bool:
        """Return whether the workbook has a record schema."""
        # A header row is required before records can be added or exported.
        return bool(len(self.frame.columns))

    @property
    def has_unique_columns(self) -> bool:
        """Return whether every workbook header maps to one unambiguous record field."""
        # Record dialogs use header names as field keys, requiring uniqueness for safe CRUD.
        return not self.frame.columns.has_duplicates

    @property
    def is_dirty(self) -> bool:
        """Return whether unsaved CRUD history exists."""
        # Saving clears the history, making this an accurate unsaved-change indicator.
        return bool(self._undo_stack)

    @property
    def can_undo(self) -> bool:
        """Return whether a prior unsaved DataFrame snapshot is available."""
        # The UI uses this to enable Ctrl+Z only when it is meaningful.
        return bool(self._undo_stack)

    def set_frame(self, frame: pd.DataFrame) -> None:
        """Replace workbook data and clear all transient view/history state."""
        # Opening or refreshing a workbook establishes a clean new baseline.
        self.frame = frame.copy()
        self.filtered_frame = self.frame.copy()
        self.query = ""
        self.sort_column = None
        self.sort_ascending = True
        self.current_page = 1
        self._undo_stack.clear()

    def search(self, query: str, searcher) -> None:
        """Apply an all-column search callable and reset pagination to page one."""
        # The service-supplied searcher keeps Excel-specific searching out of this model.
        self.query = query
        self.filtered_frame = searcher(self.frame, query)
        self._apply_sort()
        self.current_page = 1

    def sort_by_column(self, column: object) -> None:
        """Sort the complete filtered result, toggling direction for repeated columns."""
        # Sorting occurs before pagination so every visible page has consistent ordering.
        self.sort_ascending = not self.sort_ascending if self.sort_column == column else True
        self.sort_column = column
        self._apply_sort()
        self.current_page = 1

    def set_page_size(self, choice: str) -> None:
        """Set a fixed size or all-rows mode and return to the first page."""
        # All mode recalculates its effective size after every new search.
        self.show_all_rows = choice == "All"
        if not self.show_all_rows:
            self.page_size = int(choice)
        self.current_page = 1

    def visible_page(self) -> pd.DataFrame:
        """Return the current filtered page while retaining source row indexes."""
        # Retained indexes allow the UI to edit or delete the correct master row.
        self.current_page = min(max(self.current_page, 1), self.page_count())
        start = (self.current_page - 1) * self.effective_page_size()
        return self.filtered_frame.iloc[start:start + self.effective_page_size()].copy()

    def page_count(self) -> int:
        """Return at least one logical page for the active filter result."""
        # The empty table state remains stable at page one.
        size = self.effective_page_size()
        return max((len(self.filtered_frame) + size - 1) // size, 1)

    def effective_page_size(self) -> int:
        """Return the selected page size adjusted for all-rows mode."""
        # A minimum of one avoids division-by-zero with an empty result set.
        return max(len(self.filtered_frame), 1) if self.show_all_rows else self.page_size

    def add_record(self, values: dict[object, object]) -> None:
        """Append a record after taking an undo snapshot."""
        # New index selection avoids reusing a deleted index unexpectedly.
        self._push_undo_snapshot()
        next_index = max(self.frame.index) + 1 if len(self.frame.index) else 0
        self.frame.loc[next_index] = values

    def update_record(self, index, values: dict[object, object]) -> None:
        """Replace one source record after taking an undo snapshot."""
        # The UI validates indexes and fields before invoking this mutation.
        self._push_undo_snapshot()
        self.frame.loc[index] = values

    def ensure_column(self, column: object, default: object = "") -> bool:
        """Add a workbook column with a default value and make the schema change undoable."""
        # Schema expansion is needed for optional features such as PhotoPath without rewriting existing workbooks.
        return self.ensure_columns((column,), default)

    def ensure_columns(self, columns, default: object = "") -> bool:
        """Append missing columns in one undoable schema migration without changing existing column order."""
        # A single snapshot lets users undo an automatic field upgrade as one coherent action.
        missing = [column for column in columns if column not in self.frame.columns]
        if not missing:
            return False
        self._push_undo_snapshot()
        for column in missing:
            self.frame[column] = default
        return True

    def ensure_column_values(self, defaults: dict[object, object]) -> bool:
        """Append missing columns and fill blank values without reordering existing data."""
        # Server metadata needs both a safe schema migration and usable values for older records.
        missing = [column for column in defaults if column not in self.frame.columns]
        blank_columns = [column for column in defaults if column in self.frame.columns and self.frame[column].map(self._is_blank).any()]
        if not missing and not blank_columns:
            return False
        self._push_undo_snapshot()
        for column in missing:
            self.frame[column] = defaults[column]
        for column in blank_columns:
            self.frame.loc[self.frame[column].map(self._is_blank), column] = defaults[column]
        return True

    def delete_record(self, index) -> None:
        """Remove one source record after taking an undo snapshot."""
        # Only master DataFrame state changes; no Excel write occurs here.
        self._push_undo_snapshot()
        self.frame = self.frame.drop(index=index)

    def undo(self) -> bool:
        """Restore the latest unsaved snapshot and return whether one existed."""
        # Undo remains limited to this session's unsaved DataFrame operations.
        if not self._undo_stack:
            return False
        self.frame = self._undo_stack.pop()
        return True

    def mark_saved(self) -> None:
        """Clear undo history after a successful save or external reload."""
        # Saved changes are intentionally outside the scope of unsaved undo.
        self._undo_stack.clear()

    def _apply_sort(self) -> None:
        """Apply current sort state to the full filtered DataFrame."""
        # Stable string sorting supports mixed Excel data types consistently.
        if self.sort_column in self.filtered_frame.columns:
            self.filtered_frame = self.filtered_frame.sort_values(
                self.sort_column, ascending=self.sort_ascending, kind="stable", key=lambda values: values.astype(str)
            )

    def _push_undo_snapshot(self) -> None:
        """Save a capped deep-copy snapshot before a DataFrame mutation."""
        # Twenty snapshots balance useful undo depth with predictable memory use.
        self._undo_stack.append(self.frame.copy(deep=True))
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)

    @staticmethod
    def _is_blank(value: object) -> bool:
        """Return whether a cell lacks a meaningful value for a safe default migration."""
        return value is None or pd.isna(value) or (isinstance(value, str) and not value.strip())
