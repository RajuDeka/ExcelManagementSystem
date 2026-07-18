"""Dynamic dialog for adding and editing Excel records."""

from collections.abc import Mapping

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit


class RecordDialog(QDialog):
    """Presents one text editor for each workbook column."""

    def __init__(self, columns: list[object], values: Mapping[object, object] | None = None, parent=None) -> None:
        """Create a record editor using the supplied column names and values."""
        super().__init__(parent)
        self.setWindowTitle("Edit Record" if values is not None else "Add Record")
        self.setMinimumWidth(440)
        self._fields: dict[object, QLineEdit] = {}
        layout = QFormLayout(self)
        for column in columns:
            field = QLineEdit("" if values is None else str(values.get(column, "")))
            self._fields[column] = field
            layout.addRow(f"{column}:", field)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self) -> dict[object, str]:
        """Return entered record values keyed by column name."""
        # Keep raw strings; pandas/openpyxl preserve user-entered spreadsheet values.
        return {column: field.text() for column, field in self._fields.items()}
