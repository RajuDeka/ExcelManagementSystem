"""Administrator dialog for managed custom person-field definitions."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from models.field_definition import FieldDefinition
from models.field_definition import DATA_TYPES
from repositories.repository import RecordRepository, RepositoryError
from utils.dialogs import confirm, show_error, show_info


class FieldManagerDialog(QDialog):
    """Allow administrators to create and maintain FieldDefinitions without editing raw Excel columns."""

    definitions_changed = Signal(object)

    def __init__(self, repository: RecordRepository, username: str, parent=None) -> None:
        """Create a manager working on an in-memory definition list until the workbook is saved."""
        super().__init__(parent)
        self._repository = repository
        self._definitions = repository.list_field_definitions()
        self._username = username
        self.setWindowTitle("Manage Custom Fields")
        self.resize(920, 600)
        self._build_ui()
        self._refresh_table()

    def _build_ui(self) -> None:
        """Build the definition table, form, and implemented management actions."""
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Custom fields are stored in the workbook's FieldDefinitions worksheet."))
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Field Name", "Display Label", "Data Type", "Section", "Active", "Order"])
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setSelectionMode(QTableWidget.SingleSelection)
        self._table.itemSelectionChanged.connect(self._load_selected)
        layout.addWidget(self._table, 1)

        form = QFormLayout()
        self._field_name = QLineEdit()
        self._field_name.setPlaceholderText("e.g. MedicalCategory")
        self._label = QLineEdit()
        self._data_type = QComboBox()
        self._data_type.addItems(DATA_TYPES)
        self._section = QLineEdit("Custom Information")
        self._order = QSpinBox()
        self._order.setRange(0, 10000)
        self._choices = QLineEdit()
        self._choices.setPlaceholderText("Choice A | Choice B")
        self._required = QCheckBox("Required")
        self._active = QCheckBox("Active")
        self._active.setChecked(True)
        self._editable_by_editor = QCheckBox("Editors may edit")
        self._editable_by_editor.setChecked(True)
        form.addRow("Field name", self._field_name)
        form.addRow("Display label", self._label)
        form.addRow("Data type", self._data_type)
        form.addRow("Section", self._section)
        form.addRow("Display order", self._order)
        form.addRow("Choices", self._choices)
        form.addRow(self._required)
        form.addRow(self._active)
        form.addRow(self._editable_by_editor)
        layout.addLayout(form)

        actions = QHBoxLayout()
        for title, callback in (("Add Field", self._add_field), ("Update Selected", self._update_selected),
                                ("Move Up", lambda: self._move_selected(-1)), ("Move Down", lambda: self._move_selected(1)),
                                ("Enable / Disable", self._toggle_active), ("Delete Selected", self._delete_selected)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)

    def _refresh_table(self) -> None:
        """Render definitions in their configured order while retaining FieldId on each row item."""
        definitions = self._definitions
        self._table.setRowCount(len(definitions))
        for row, definition in enumerate(definitions):
            values = [definition.field_name, definition.display_label, definition.data_type, definition.section,
                      "Yes" if definition.active else "No", str(definition.display_order)]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(32, definition.field_id)
                self._table.setItem(row, column, item)
        self._table.resizeColumnsToContents()

    def _selected_definition(self) -> FieldDefinition | None:
        """Return the definition associated with the currently selected table row."""
        row = self._table.currentRow()
        if row < 0 or self._table.item(row, 0) is None:
            return None
        field_id = self._table.item(row, 0).data(32)
        return next((item for item in self._definitions if item.field_id == field_id), None)

    def _load_selected(self) -> None:
        """Copy the selected definition into the editable form."""
        definition = self._selected_definition()
        if definition is None:
            return
        self._field_name.setText(definition.field_name)
        self._label.setText(definition.display_label)
        self._data_type.setCurrentText(definition.data_type)
        self._section.setText(definition.section)
        self._order.setValue(definition.display_order)
        self._choices.setText(definition.choices)
        self._required.setChecked(definition.required)
        self._active.setChecked(definition.active)
        self._editable_by_editor.setChecked(definition.editable_by_editor)

    def _form_values(self) -> dict[str, object]:
        """Return the current form inputs in the service's definition schema."""
        return {"FieldName": self._field_name.text(), "DisplayLabel": self._label.text(),
                "DataType": self._data_type.currentText(), "Section": self._section.text(),
                "DisplayOrder": self._order.value(), "Required": self._required.isChecked(),
                "Active": self._active.isChecked(), "EditableByEditor": self._editable_by_editor.isChecked(),
                "Choices": self._choices.text()}

    def _add_field(self) -> None:
        """Create one new stable definition and notify the parent of the changed in-memory schema."""
        try:
            self._repository.create_field_definition(self._form_values(), self._username)
            self._changed()
        except RepositoryError as error:
            show_error(self, str(error), "Custom Field Validation")

    def _update_selected(self) -> None:
        """Update the selected definition without changing its FieldId or stored records values."""
        definition = self._selected_definition()
        if definition is None:
            show_error(self, "Select a custom field first.")
            return
        try:
            self._repository.update_field_definition(definition, self._form_values())
            self._changed()
        except RepositoryError as error:
            show_error(self, str(error), "Custom Field Validation")

    def _move_selected(self, distance: int) -> None:
        """Move one selected definition within its section by updating display-order metadata only."""
        definition = self._selected_definition()
        if definition is None:
            show_error(self, "Select a custom field first.")
            return
        same_section = [item for item in self._definitions if item.section == definition.section]
        position = same_section.index(definition)
        target = position + distance
        if target < 0 or target >= len(same_section):
            return
        same_section[position], same_section[target] = same_section[target], same_section[position]
        for order, item in enumerate(same_section):
            self._repository.update_field_definition(item, self._form_values_for(item, display_order=order))
        self._changed()

    def _toggle_active(self) -> None:
        """Enable or disable a field definition without removing its existing Records data."""
        definition = self._selected_definition()
        if definition is None:
            show_error(self, "Select a custom field first.")
            return
        self._repository.update_field_definition(definition, self._form_values_for(definition, active=not definition.active))
        self._changed()

    def _delete_selected(self) -> None:
        """Delete an unused definition or soft-delete it when Records values must be retained."""
        definition = self._selected_definition()
        if definition is None:
            show_error(self, "Select a custom field first.")
            return
        if not confirm(self, f"Delete custom field '{definition.display_label}'?"):
            return
        if self._repository.delete_field_definition(definition):
            show_info(self, "The field has saved values, so it was disabled instead of deleted.")
        self._changed()

    def _changed(self) -> None:
        """Refresh the manager and publish a defensive definition copy to the main window."""
        self._definitions = self._repository.list_field_definitions()
        self._refresh_table()
        self.definitions_changed.emit(list(self._definitions))

    @staticmethod
    def _form_values_for(definition: FieldDefinition, **changes) -> dict[str, object]:
        """Return editable definition values from an existing definition plus supplied changes."""
        values = {"FieldName": definition.field_name, "DisplayLabel": definition.display_label,
                  "DataType": definition.data_type, "Section": definition.section, "DisplayOrder": definition.display_order,
                  "Required": definition.required, "Active": definition.active,
                  "EditableByEditor": definition.editable_by_editor, "Choices": definition.choices}
        values.update({key.title().replace("_", ""): value for key, value in changes.items()})
        if "display_order" in changes:
            values["DisplayOrder"] = changes["display_order"]
        if "active" in changes:
            values["Active"] = changes["active"]
        return values
