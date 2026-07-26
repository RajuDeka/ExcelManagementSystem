"""Headless checks for the administrator-only audit history presentation."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QAbstractItemView
    QT_AVAILABLE = True
except ImportError:
    QT_AVAILABLE = False


@unittest.skipUnless(QT_AVAILABLE, "PySide6 is required for audit history window tests.")
class AuditHistoryWindowTests(unittest.TestCase):
    """Ensure the desktop audit screen is read-only and delegates filtering/export to the repository."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create one headless Qt application for all dialog checks."""
        cls.application = QApplication.instance() or QApplication([])

    def test_entries_are_read_only_and_filtered_through_repository(self) -> None:
        """Render server entries without exposing any desktop mutation capability."""
        from ui.audit_history_window import AuditHistoryWindow

        class AuditRepository:
            """Small deterministic repository fake for the UI boundary."""

            def __init__(self) -> None:
                self.filters = None

            def list_audit(self, username="", action="", record_id="", limit=500):
                self.filters = (username, action, record_id, limit)
                return [{"timestamp": "2026-07-26T10:00:00+00:00", "username": "admin",
                         "client_computer": "PC-01", "action": "record_updated", "record_id": "0",
                         "changed_fields": ["Name"], "old_value": {"Name": "Old"},
                         "new_value": {"Name": "New"}, "success": True}]

        repository = AuditRepository()
        window = AuditHistoryWindow(repository)
        self.assertEqual(window._table.rowCount(), 1)
        self.assertEqual(window._table.editTriggers(), QAbstractItemView.NoEditTriggers)
        window._username.setText("admin")
        window._action.setText("record_updated")
        window._record_id.setText("0")
        window.load_entries()
        self.assertEqual(repository.filters[:3], ("admin", "record_updated", "0"))
        window.close()

    def test_partial_failure_event_does_not_crash_the_dialog(self) -> None:
        """Display audit failures that have an error but no changed-field list."""
        from ui.audit_history_window import AuditHistoryWindow

        class AuditRepository:
            """Return the same partial event written by a failed server action."""

            def list_audit(self, username="", action="", record_id="", limit=500):
                return [{"timestamp": "2026-07-26T10:00:00+00:00", "username": "admin",
                         "action": "field_definition_created", "success": False, "error": "Reserved field"}]

        window = AuditHistoryWindow(AuditRepository())
        self.assertEqual(window._table.rowCount(), 1)
        self.assertEqual(window._table.item(0, 5).text(), "")
        self.assertIn("Reserved field", window._table.item(0, 7).text())
        window.close()
