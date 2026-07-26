"""Dynamic dialog for adding and editing Excel records."""

from collections.abc import Mapping

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
                               QScrollArea, QVBoxLayout, QWidget)


class RecordDialog(QDialog):
    """Presents one text editor for each workbook column."""

    def __init__(self, columns: list[object], values: Mapping[object, object] | None = None,
                 hidden_columns: set[object] | None = None, parent=None) -> None:
        """Create a record editor using the supplied column names and values."""
        super().__init__(parent)
        self.setWindowTitle("EDIT RECORD" if values is not None else "ADD RECORD")
        self.resize(500, 620)
        self.setMinimumSize(420, 420)
        self._columns = list(columns)
        self._hidden_columns = hidden_columns or set()
        self._hidden_values = {
            column: "" if values is None else values.get(column, "")
            for column in self._columns if column in self._hidden_columns
        }
        self._fields: dict[object, QLineEdit] = {}
        outer = QVBoxLayout(self)
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        content = QWidget()
        layout = QFormLayout(content)
        layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for column in self._columns:
            if column in self._hidden_columns:
                continue
            field = QLineEdit("" if values is None else str(values.get(column, "")))
            self._fields[column] = field
            layout.addRow(f"{str(column).upper()}:", field)
        scroll_area.setWidget(content)
        outer.addWidget(scroll_area)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("SAVE")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("CANCEL")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def values(self) -> dict[object, str]:
        """Return entered record values keyed by column name."""
        # Keep raw strings; pandas/openpyxl preserve user-entered spreadsheet values.
        return self._hidden_values | {column: field.text() for column, field in self._fields.items()}
