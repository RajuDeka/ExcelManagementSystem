"""Tests for local table-column visibility preferences."""

import importlib.util
import os
import unittest


PYSIDE6_AVAILABLE = importlib.util.find_spec("PySide6") is not None
if PYSIDE6_AVAILABLE:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is required for column visibility tests.")
class ColumnVisibilityDialogTests(unittest.TestCase):
    """Verify hiding affects only the local displayed-column preference."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create the shared headless Qt application for dialog tests."""
        cls.application = QApplication.instance() or QApplication([])

    def test_hidden_columns_returns_unchecked_names(self) -> None:
        """Return column names, rather than fragile table positions, for persistence."""
        from ui.column_visibility_dialog import ColumnVisibilityDialog

        dialog = ColumnVisibilityDialog(["Army Number", "Name", "Remarks"], {"Remarks"})
        self.assertEqual(dialog.hidden_columns(), {"Remarks"})
        dialog._columns.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(dialog.hidden_columns(), {"Name", "Remarks"})

    def test_show_all_restores_every_column(self) -> None:
        """Allow users to recover from hiding every table column."""
        from ui.column_visibility_dialog import ColumnVisibilityDialog

        dialog = ColumnVisibilityDialog(["Army Number", "Name"], {"Army Number", "Name"})
        dialog._show_all()
        self.assertEqual(dialog.hidden_columns(), set())


if __name__ == "__main__":
    unittest.main()
