"""Dialog for choosing which workbook columns are visible in the main table."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout


class ColumnVisibilityDialog(QDialog):
    """Let a user hide or restore table columns without changing workbook data."""

    def __init__(self, columns: list[object], hidden_columns: set[str], parent=None) -> None:
        """Build one checkable list where checked columns are visible."""
        super().__init__(parent)
        self.setWindowTitle("VISIBLE COLUMNS")
        self.setMinimumSize(420, 500)
        layout = QVBoxLayout(self)
        description = QLabel("Choose the columns to show in this table. This only changes the local display; it never deletes Excel data.")
        description.setWordWrap(True)
        layout.addWidget(description)
        self._columns = QListWidget()
        for column in columns:
            item = QListWidgetItem(str(column))
            item.setData(Qt.ItemDataRole.UserRole, str(column))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if str(column) in hidden_columns else Qt.CheckState.Checked)
            self._columns.addItem(item)
        layout.addWidget(self._columns, 1)
        actions = QHBoxLayout()
        show_all = QPushButton("SHOW ALL")
        show_all.clicked.connect(self._show_all)
        hide_all = QPushButton("HIDE ALL")
        hide_all.clicked.connect(self._hide_all)
        actions.addWidget(show_all)
        actions.addWidget(hide_all)
        actions.addStretch()
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def hidden_columns(self) -> set[str]:
        """Return the selected column names that should be hidden in the table."""
        # Persist names rather than section numbers because workbook columns can be reordered.
        return {
            str(self._columns.item(row).data(Qt.ItemDataRole.UserRole))
            for row in range(self._columns.count())
            if self._columns.item(row).checkState() == Qt.CheckState.Unchecked
        }

    def _show_all(self) -> None:
        """Mark every displayed column as visible."""
        for row in range(self._columns.count()):
            self._columns.item(row).setCheckState(Qt.CheckState.Checked)

    def _hide_all(self) -> None:
        """Mark every displayed column as hidden until the user restores selected ones."""
        for row in range(self._columns.count()):
            self._columns.item(row).setCheckState(Qt.CheckState.Unchecked)
