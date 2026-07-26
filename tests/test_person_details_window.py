"""Optional PySide6 tests for the dedicated person-details window."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PYSIDE6_AVAILABLE = importlib.util.find_spec("PySide6") is not None
if PYSIDE6_AVAILABLE:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QComboBox, QGroupBox, QLineEdit, QPlainTextEdit, QPushButton


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is required for person-details window tests.")
class PersonDetailsWindowTests(unittest.TestCase):
    """Verify the form chooses suitable editors and respects user permissions."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create one headless QApplication shared by dialog tests."""
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """Create representative columns from an existing personnel workbook."""
        self.columns = ["Army Number", "Rank", "Name", "Company", "Remarks", "Feedback", "Observations",
                        "Previous Awards", "Courses", "Special Achievements", "General Notes"]
        self.values = {
            "Army Number": "EX001",
            "Rank": "Hav",
            "Name": "Aarav Sharma",
            "Company": "Alpha",
            "Remarks": "Initial remark",
            "Feedback": "Initial feedback",
            "Observations": "Initial observation",
            "Previous Awards": "Service Medal",
            "Courses": "Leadership",
            "Special Achievements": "Commended",
            "General Notes": "Initial notes",
        }

    def test_viewer_form_is_read_only_and_cannot_save(self) -> None:
        """Prevent Viewer users from changing record details."""
        from ui.person_details_window import PersonDetailsWindow

        window = PersonDetailsWindow(self.columns, self.values, can_edit=False)
        self.assertTrue(all(editor.isReadOnly() for editor in window._editors.values()))
        save_button = window.findChild(QPushButton, "saveDetailsButton")
        self.assertIsNotNone(save_button)
        self.assertFalse(save_button.isEnabled())
        for name in ("uploadPhotoButton", "changePhotoButton", "removePhotoButton"):
            self.assertFalse(window.findChild(QPushButton, name).isEnabled())

    def test_editor_form_uses_multiline_fields_and_returns_values(self) -> None:
        """Use long-text editors for the defined note fields and retain all column keys."""
        from ui.person_details_window import PersonDetailsWindow

        window = PersonDetailsWindow(self.columns, self.values, can_edit=True)
        self.assertIsInstance(window._editors["Name"], QLineEdit)
        self.assertIsInstance(window._editors["Remarks"], QPlainTextEdit)
        self.assertTrue(all(isinstance(window._editors[field], QPlainTextEdit) for field in self.columns[4:]))
        self.assertEqual({group.title() for group in window.findChildren(QGroupBox)},
                         {"BASIC DETAILS", "NOTES AND FEEDBACK", "PROFESSIONAL RECORD"})
        window._editors["Remarks"].setPlainText("Updated remark")
        self.assertEqual(window.values()["Remarks"], "Updated remark")
        self.assertEqual(set(window.values()), set(self.columns))
        self.assertTrue(window._has_unsaved_changes())
        self.assertTrue(window.has_unsaved_changes())

    def test_closing_changed_details_requires_discard_confirmation(self) -> None:
        """Keep edited text open when the user declines the close/discard prompt."""
        from ui.person_details_window import PersonDetailsWindow

        window = PersonDetailsWindow(self.columns, self.values, can_edit=True)
        window.show()
        self.application.processEvents()
        window._editors["Feedback"].setPlainText("Unsaved")
        with patch("ui.person_details_window.confirm", return_value=False):
            window.reject()
        self.assertTrue(window.isVisible())
        with patch("ui.person_details_window.confirm", return_value=True):
            window.reject()
        self.assertFalse(window.isVisible())

    def test_custom_definition_generates_typed_control_and_editor_permission(self) -> None:
        """Render active managed fields dynamically while respecting EditableByEditor."""
        from services.custom_field_service import CustomFieldService
        from ui.person_details_window import PersonDetailsWindow

        service = CustomFieldService()
        definition = service.create_definition([], {
            "FieldName": "SecurityLevel", "DisplayLabel": "Security Level", "DataType": "Choice list",
            "Section": "Clearance", "DisplayOrder": 0, "EditableByEditor": False, "Choices": "Low | High",
        }, "admin")
        values = self.values | {definition.storage_column: "Low"}
        columns = [*self.columns, definition.storage_column]
        editor_window = PersonDetailsWindow(columns, values, can_edit=True, custom_definitions=[definition], is_admin=False)
        editor = editor_window._custom_editors[definition.field_id]
        self.assertIsInstance(editor, QComboBox)
        self.assertFalse(editor.isEnabled())
        admin_window = PersonDetailsWindow(columns, values, can_edit=True, custom_definitions=[definition], is_admin=True)
        admin_editor = admin_window._custom_editors[definition.field_id]
        self.assertTrue(admin_editor.isEnabled())
        admin_editor.setCurrentText("High")
        self.assertEqual(admin_window.values()[definition.storage_column], "High")

    def test_main_window_reuses_one_details_window_and_updates_memory(self) -> None:
        """Reuse an open record dialog and save its changes through WorkbookState."""
        from models.session import Session
        from models.user import User, UserRole
        from services.auth_service import AuthService
        from repositories.local_repository import LocalRepository
        from services.settings_service import SettingsService
        from ui.main_window import MainWindow
        import pandas as pd

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = Session(User("editor", "unused", UserRole.EDITOR))
            settings_service = SettingsService(root / "config.json")
            repository = LocalRepository(AuthService(root / "users.json"), settings_service.load(), root)
            window = MainWindow(session, repository, settings_service)
            repository._state.set_frame(pd.DataFrame([self.values]))
            window._refresh_view()
            window._table.selectRow(0)
            window.view_details()
            details_window = next(iter(window._details_windows.values()))
            window.view_details()
            self.assertEqual(len(window._details_windows), 1)
            details_window._editors["Remarks"].setPlainText("Saved from details")
            window._save_person_details(0, details_window, details_window.values())
            self.assertEqual(repository.get_record(0)["Remarks"], "Saved from details")
            self.assertTrue(repository.is_dirty)
            repository._state.mark_saved()
            window.close()


if __name__ == "__main__":
    unittest.main()
