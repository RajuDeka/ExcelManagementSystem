"""Administrator-only audit history viewer backed by the central server API."""

from collections.abc import Mapping
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from repositories.repository import RepositoryError
from utils.dialogs import show_error, show_info


class AuditHistoryWindow(QDialog):
    """Display non-editable server audit events with simple administrator filters and Excel export."""

    def __init__(self, repository, parent=None) -> None:
        """Create a read-only audit dialog using the supplied server-backed repository."""
        super().__init__(parent)
        self._repository = repository
        self.setWindowTitle("AUDIT HISTORY")
        self.resize(980, 580)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._username = QLineEdit()
        self._action = QLineEdit()
        self._record_id = QLineEdit()
        form.addRow("USERNAME", self._username)
        form.addRow("ACTION", self._action)
        form.addRow("RECORD ID", self._record_id)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        load = QPushButton("LOAD")
        load.clicked.connect(self.load_entries)
        export = QPushButton("EXPORT")
        export.clicked.connect(self.export_entries)
        buttons.addWidget(load)
        buttons.addWidget(export)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._table = QTableWidget()
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setColumnCount(8)
        self._table.setHorizontalHeaderLabels(["TIMESTAMP", "USERNAME", "COMPUTER", "ACTION", "RECORD ID", "FIELDS", "SUCCESS", "DETAILS"])
        layout.addWidget(self._table)
        self.load_entries()

    def load_entries(self) -> None:
        """Load filtered central audit entries; desktop users cannot edit the returned records."""
        try:
            entries = self._repository.list_audit(self._username.text(), self._action.text(), self._record_id.text())
        except RepositoryError as error:
            show_error(self, str(error))
            return
        if not isinstance(entries, list):
            show_error(self, "Audit history returned an invalid response from the server.")
            return
        self._table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            values = self._row_values(entry)
            for column, value in enumerate(values):
                self._table.setItem(row, column, QTableWidgetItem(str(value)))
        self._table.resizeColumnsToContents()

    @staticmethod
    def _row_values(entry: object) -> list[str]:
        """Normalize every audit event type so partial failure events cannot crash the dialog."""
        if not isinstance(entry, Mapping):
            return ["", "", "", "INVALID EVENT", "", "", "", "The server stored an unreadable audit event."]
        fields = entry.get("changed_fields") or []
        if isinstance(fields, str):
            fields = [fields]
        elif not isinstance(fields, (list, tuple, set)):
            fields = [str(fields)]
        details = {"old": entry.get("old_value"), "new": entry.get("new_value")} if entry.get("old_value") is not None else entry.get("error", "")
        return [str(entry.get("timestamp", "")), str(entry.get("username", "")), str(entry.get("client_computer", "")),
                str(entry.get("action", "")), str(entry.get("record_id", "")), ", ".join(str(field) for field in fields),
                str(entry.get("success", "")), str(details)]

    def export_entries(self) -> None:
        """Export the active central-audit filter result to an administrator-selected Excel file."""
        path, _ = QFileDialog.getSaveFileName(self, "Export Audit History", "audit_history.xlsx", "Excel Workbooks (*.xlsx)")
        if not path:
            return
        try:
            saved = self._repository.export_audit(path, self._username.text(), self._action.text(), self._record_id.text())
            show_info(self, f"Audit history exported to:\n{saved}")
        except RepositoryError as error:
            show_error(self, str(error))
