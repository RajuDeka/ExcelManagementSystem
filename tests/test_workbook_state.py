"""Unit tests for UI-independent in-memory workbook table state."""

import unittest

import pandas as pd

from models.workbook_state import WorkbookState
from services.excel_service import ExcelService


class WorkbookStateTests(unittest.TestCase):
    """Verify reusable filtering, pagination, sorting, and unsaved undo behavior."""

    def setUp(self) -> None:
        """Create a small deterministic workbook state fixture."""
        self.state = WorkbookState(page_size=2)
        self.state.set_frame(pd.DataFrame({"ID": [3, 1, 2], "Name": ["Ada", "Grace", "Lin"]}))

    def test_search_and_sort_apply_before_pagination(self) -> None:
        """Sort all filtered records, then expose only the selected page."""
        # Source indexes survive view operations for correct later edits/deletions.
        self.state.search("", ExcelService.search_all_columns)
        self.state.sort_by_column("ID")
        self.assertEqual(self.state.visible_page()["ID"].tolist(), [1, 2])
        self.state.current_page = 2
        self.assertEqual(self.state.visible_page()["ID"].tolist(), [3])

    def test_mutations_are_undoable_until_marked_saved(self) -> None:
        """Keep unsaved mutations reversible and clear history after a save boundary."""
        # WorkbookState never writes Excel; it only owns the in-memory DataFrame.
        self.state.add_record({"ID": 4, "Name": "New"})
        self.assertTrue(self.state.is_dirty)
        self.assertEqual(len(self.state.frame), 4)
        self.assertTrue(self.state.undo())
        self.assertEqual(len(self.state.frame), 3)
        self.state.mark_saved()
        self.assertFalse(self.state.can_undo)

    def test_all_rows_mode_recalculates_after_search(self) -> None:
        """Use all visible rows for one page without retaining a stale count."""
        # All mode tracks the result set rather than a one-time size value.
        self.state.set_page_size("All")
        self.assertEqual(len(self.state.visible_page()), 3)
        self.state.search("Ada", ExcelService.search_all_columns)
        self.assertEqual(self.state.page_count(), 1)
        self.assertEqual(len(self.state.visible_page()), 1)

    def test_duplicate_headers_are_detected_for_safe_crud_gating(self) -> None:
        """Flag duplicate header names that cannot safely map to record-dialog fields."""
        # Read/export remain possible; only key-based CRUD needs the safety guard.
        self.state.set_frame(pd.DataFrame([["A", "B"]], columns=["Name", "Name"]))
        self.assertFalse(self.state.has_unique_columns)


if __name__ == "__main__":
    unittest.main()
