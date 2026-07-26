"""Dedicated, schema-driven dialog for viewing and updating one workbook record."""

from collections.abc import Mapping
from PySide6.QtCore import QDate, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from models.person_fields import ADDITIONAL_INFORMATION_SECTIONS, is_additional_information_field
from models.field_definition import FieldDefinition, active_definitions, choice_values, is_custom_storage_column
from models.person_fields import PHOTO_PATH_COLUMN
from repositories.repository import RecordRepository, RepositoryError
from ui.background_worker import run_in_background
from utils.dialogs import confirm, show_error


class PersonDetailsWindow(QDialog):
    """Display a record in a scrollable detail form without changing table editing."""

    save_requested = Signal(object)

    def __init__(self, columns: list[object], values: Mapping[object, object], can_edit: bool,
                 repository: RecordRepository | None = None, record_index=None, photo_error: str = "",
                 custom_definitions: list[FieldDefinition] | None = None,
                 is_admin: bool = False, parent=None) -> None:
        """Create a role-aware details window for one row of the active workbook."""
        super().__init__(parent)
        self._columns = list(columns)
        self._values = values
        self._can_edit = can_edit
        self._repository = repository
        self._record_index = record_index
        self._photo_error = photo_error
        self._custom_definitions = custom_definitions or []
        self._is_admin = is_admin
        self._photo_path = self._display_value(values.get(PHOTO_PATH_COLUMN))
        self._original_photo_path = self._photo_path
        self._photo_changed = False
        self._photo_operation_active = False
        self._photo_load_generation = 0
        self._editors: dict[object, QLineEdit | QPlainTextEdit] = {}
        self._custom_editors: dict[str, QWidget] = {}
        self.setWindowTitle(self._title_for_record())
        self.resize(900, 680)
        self.setMinimumSize(700, 520)
        self._build_ui()
        self._initial_values = self.values()

    def values(self) -> dict[object, str]:
        """Return the current field values keyed by their original Excel headers."""
        # Keep values as strings because the existing record workflow uses the same convention.
        values = {}
        for column in self._columns:
            if column == PHOTO_PATH_COLUMN:
                values[column] = self._photo_path
            elif definition := self._definition_for_storage_column(column):
                values[column] = self._custom_value(definition)
            elif is_custom_storage_column(column):
                values[column] = self._display_value(self._values.get(column))
            else:
                editor = self._editors[column]
                values[column] = editor.toPlainText() if isinstance(editor, QPlainTextEdit) else editor.text()
        return values

    def finalize_photo_change(self) -> None:
        """Permanently discard any archived previous photo after a successful detail save."""
        # The repository finalizes staged local photo archives as part of update_record().
        self._photo_changed = False
        self._original_photo_path = self._photo_path
        self._initial_values = self.values()

    def has_unsaved_changes(self) -> bool:
        """Return whether this dialog contains edits that must not be overwritten by synchronization."""
        return self._has_unsaved_changes()

    def has_active_photo_operation(self) -> bool:
        """Return whether a server photo operation is still using this record's version."""
        return self._photo_operation_active

    def reload_values(self, values: Mapping[object, object]) -> None:
        """Replace unedited controls with the latest server values and refresh the profile photo preview."""
        self._values = values
        self._photo_path = self._display_value(values.get(PHOTO_PATH_COLUMN))
        self._original_photo_path = self._photo_path
        self._photo_changed = False
        for column, editor in self._editors.items():
            value = self._display_value(values.get(column))
            if isinstance(editor, QPlainTextEdit):
                editor.setPlainText(value)
            else:
                editor.setText(value)
        for column in self._columns:
            definition = self._definition_for_storage_column(column)
            if definition is None:
                continue
            editor = self._custom_editors.get(definition.field_id)
            value = self._display_value(values.get(column))
            if isinstance(editor, QPlainTextEdit):
                editor.setPlainText(value)
            elif isinstance(editor, QComboBox):
                editor.setCurrentText(value)
            elif isinstance(editor, QDateEdit):
                parsed = QDate.fromString(value, "yyyy-MM-dd")
                editor.setDate(parsed if parsed.isValid() else editor.minimumDate())
            elif isinstance(editor, QLineEdit):
                editor.setText(value)
        self._refresh_photo_preview()
        self._initial_values = self.values()

    def reject(self) -> None:
        """Restore a staged photo when cancelling the record-details dialog."""
        # Cancel must not silently discard edited text or leave an orphaned replacement photo.
        if self._has_unsaved_changes() and not confirm(self, "Discard unsaved person details?"):
            return
        if self._repository is not None and self._record_index is not None:
            self._repository.rollback_photo_change(self._record_index)
        self._photo_changed = False
        super().reject()

    def discard_unsaved_changes(self) -> None:
        """Close immediately after an external action has already received discard confirmation."""
        # Main-window delete uses this to avoid a second confirmation after its own delete prompt.
        if self._repository is not None and self._record_index is not None:
            self._repository.rollback_photo_change(self._record_index)
        self._photo_changed = False
        super().reject()

    def _build_ui(self) -> None:
        """Build the scrollable photo, basic-detail, and additional-detail sections."""
        outer = QVBoxLayout(self)
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(18, 18, 18, 18)
        content_layout.setSpacing(16)

        upper = QHBoxLayout()
        upper.setSpacing(18)
        upper.addWidget(self._build_photo_panel(), 0, Qt.AlignmentFlag.AlignTop)
        basic_group = QGroupBox("BASIC DETAILS")
        basic_layout = QFormLayout(basic_group)
        basic_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for column in self._columns:
            if column != PHOTO_PATH_COLUMN and not is_additional_information_field(column) and not is_custom_storage_column(column):
                basic_layout.addRow(f"{str(column).upper()}:", self._create_single_line_editor(column))
        upper.addWidget(basic_group, 1)
        content_layout.addLayout(upper)

        additional_columns = self._additional_columns_by_name()
        for section_name, field_names in ADDITIONAL_INFORMATION_SECTIONS:
            section_columns = [additional_columns[field.casefold()] for field in field_names if field.casefold() in additional_columns]
            if section_columns:
                additional_group = QGroupBox(section_name.upper())
                additional_layout = QFormLayout(additional_group)
                additional_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
                for column in section_columns:
                    additional_layout.addRow(f"{str(column).upper()}:", self._create_multiline_editor(column))
                content_layout.addWidget(additional_group)
        self._add_custom_field_sections(content_layout)
        content_layout.addStretch()
        scroll_area.setWidget(content)
        outer.addWidget(scroll_area)

        footer = QHBoxLayout()
        footer.addStretch()
        save_button = QPushButton("SAVE")
        save_button.setObjectName("saveDetailsButton")
        save_button.setEnabled(self._can_edit)
        save_button.clicked.connect(lambda: self.save_requested.emit(self.values()))
        self._save_button = save_button
        cancel_button = QPushButton("CANCEL")
        cancel_button.clicked.connect(self.reject)
        close_button = QPushButton("CLOSE")
        close_button.clicked.connect(self.reject)
        footer.addWidget(save_button)
        footer.addWidget(cancel_button)
        footer.addWidget(close_button)
        outer.addLayout(footer)

    def _build_photo_panel(self) -> QWidget:
        """Build the non-editable profile-photo panel for this record."""
        panel = QFrame()
        panel.setObjectName("photoPanel")
        panel.setFixedWidth(175)
        layout = QVBoxLayout(panel)
        title = QLabel("PROFILE PHOTO")
        title.setObjectName("sectionTitle")
        self._photo_preview = QLabel()
        self._photo_preview.setObjectName("photoPlaceholder")
        # Use a fixed portrait frame close to a standard passport-photo proportion.
        self._photo_preview.setFixedSize(120, 155)
        self._photo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._photo_status = QLabel()
        self._photo_status.setWordWrap(True)
        upload_button = QPushButton("UPLOAD PHOTO")
        upload_button.setObjectName("uploadPhotoButton")
        upload_button.clicked.connect(self._choose_photo)
        change_button = QPushButton("CHANGE PHOTO")
        change_button.setObjectName("changePhotoButton")
        change_button.clicked.connect(self._choose_photo)
        remove_button = QPushButton("REMOVE PHOTO")
        remove_button.setObjectName("removePhotoButton")
        remove_button.clicked.connect(self._remove_photo)
        photo_editing_allowed = self._can_edit and self._repository is not None and self._record_index is not None
        self._photo_buttons = (upload_button, change_button, remove_button)
        for button in self._photo_buttons:
            button.setEnabled(photo_editing_allowed)
        layout.addWidget(title)
        layout.addWidget(self._photo_preview, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._photo_status)
        layout.addWidget(upload_button)
        layout.addWidget(change_button)
        layout.addWidget(remove_button)
        self._refresh_photo_preview()
        if self._photo_error:
            self._photo_status.setText(self._photo_error)
        return panel

    def _choose_photo(self) -> None:
        """Ask for a supported image and stage it for the current record's next detail save."""
        if self._repository is None or self._record_index is None:
            show_error(self, self._photo_error or "Photo management is unavailable for this record.")
            return
        source, _ = QFileDialog.getOpenFileName(self, "Select Profile Photo", "", "Images (*.jpg *.jpeg *.png)")
        if not source:
            return
        self._rollback_pending_photo_change()
        self._set_photo_operation_busy(True, "Uploading photo...")
        run_in_background(
            self,
            lambda: self._repository.upload_photo(self._record_index, source),
            self._photo_upload_completed,
            self._photo_operation_failed,
        )

    def _remove_photo(self) -> None:
        """Stage removal of the current photo until the details dialog is saved or cancelled."""
        if self._repository is None or self._record_index is None:
            return
        self._rollback_pending_photo_change()
        self._set_photo_operation_busy(True, "Removing photo...")
        run_in_background(
            self,
            lambda: self._repository.remove_photo(self._record_index),
            self._photo_remove_completed,
            self._photo_operation_failed,
        )

    def _rollback_pending_photo_change(self) -> None:
        """Undo the prior staged operation before the user selects a different photo action."""
        if self._repository is not None and self._record_index is not None:
            self._repository.rollback_photo_change(self._record_index)
        self._photo_changed = False
        self._photo_path = self._original_photo_path

    def _refresh_photo_preview(self) -> None:
        """Fetch and render the managed image without blocking the details window."""
        self._photo_preview.setPixmap(QPixmap())
        if not self._photo_path:
            self._photo_preview.setText("Photo\nnot available")
            self._photo_status.setText("")
            return
        self._photo_preview.setText("Loading\nphoto...")
        self._photo_status.setText("")
        if self._repository is None or self._record_index is None:
            self._photo_load_failed(RepositoryError("Photo storage is unavailable."))
            return
        self._photo_load_generation += 1
        generation = self._photo_load_generation
        run_in_background(
            self,
            lambda: self._repository.get_photo(self._record_index),
            lambda image_data: self._photo_loaded(generation, image_data),
            lambda error: self._photo_load_failed(error, generation),
        )

    def _photo_upload_completed(self, photo_path: str) -> None:
        """Apply a completed background upload while keeping the details dialog open."""
        self._photo_path = photo_path
        self._photo_changed = True
        if PHOTO_PATH_COLUMN not in self._columns:
            self._columns.append(PHOTO_PATH_COLUMN)
        self._refresh_photo_preview()

    def _photo_remove_completed(self, photo_path: str) -> None:
        """Apply a completed background deletion while keeping the details dialog open."""
        self._photo_path = photo_path
        self._photo_changed = True
        if PHOTO_PATH_COLUMN not in self._columns:
            self._columns.append(PHOTO_PATH_COLUMN)
        self._set_photo_operation_busy(False)
        self._refresh_photo_preview()

    def _photo_operation_failed(self, error: Exception) -> None:
        """Restore controls and report an upload or removal failure on the GUI thread."""
        self._set_photo_operation_busy(False)
        show_error(self, str(error))

    def _photo_loaded(self, generation: int, image_data: bytes | None) -> None:
        """Render only the most recent asynchronously requested profile image."""
        if generation != self._photo_load_generation:
            return
        pixmap = QPixmap()
        if image_data:
            pixmap.loadFromData(image_data)
        if pixmap.isNull():
            self._photo_load_failed(RepositoryError("The saved profile photo is corrupt or unsupported."), generation)
            return
        self._photo_preview.setText("")
        target_size = QSize(120, 155)
        scaled = pixmap.scaled(target_size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                               Qt.TransformationMode.SmoothTransformation)
        left = max((scaled.width() - target_size.width()) // 2, 0)
        top = max((scaled.height() - target_size.height()) // 2, 0)
        self._photo_preview.setPixmap(scaled.copy(left, top, target_size.width(), target_size.height()))
        self._photo_status.setText("")
        if self._photo_operation_active:
            self._set_photo_operation_busy(False)

    def _photo_load_failed(self, error: Exception, generation: int | None = None) -> None:
        """Show a non-fatal photo preview error without closing the detail dialog."""
        if generation is not None and generation != self._photo_load_generation:
            return
        self._photo_preview.setText("Photo\nunavailable")
        self._photo_status.setText(str(error))
        if self._photo_operation_active:
            self._set_photo_operation_busy(False)

    def _set_photo_operation_busy(self, active: bool, message: str = "") -> None:
        """Disable conflicting actions while a server photo mutation is in progress."""
        self._photo_operation_active = active
        photo_editing_allowed = self._can_edit and self._repository is not None and self._record_index is not None
        for button in self._photo_buttons:
            button.setEnabled(photo_editing_allowed and not active)
        self._save_button.setEnabled(self._can_edit and not active)
        if active:
            self._photo_status.setText(message)

    def _create_single_line_editor(self, column: object) -> QLineEdit:
        """Create one role-aware single-line editor for a normal workbook field."""
        editor = QLineEdit(self._display_value(self._values.get(column)))
        editor.setReadOnly(not self._can_edit)
        self._editors[column] = editor
        return editor

    def _additional_columns_by_name(self) -> dict[str, object]:
        """Map canonical additional-field names to the corresponding workbook headers."""
        # Preserve a legacy workbook's header spelling while grouping the recognized fields consistently.
        return {
            " ".join(str(column).casefold().split()): column
            for column in self._columns if is_additional_information_field(column)
        }

    def _has_unsaved_changes(self) -> bool:
        """Return whether any editor or staged photo differs from the opening record state."""
        # The comparison catches text edits as well as photo replacement/removal before Excel Save.
        return self._photo_changed or self.values() != self._initial_values

    def _create_multiline_editor(self, column: object) -> QPlainTextEdit:
        """Create one role-aware multiline editor for an additional-information field."""
        editor = QPlainTextEdit(self._display_value(self._values.get(column)))
        editor.setMinimumHeight(90)
        editor.setReadOnly(not self._can_edit)
        self._editors[column] = editor
        return editor

    def _add_custom_field_sections(self, content_layout: QVBoxLayout) -> None:
        """Add controls only for active administrator-defined fields, grouped by their configured section."""
        # Records-sheet columns without a matching active definition are deliberately not exposed as UI controls.
        active = active_definitions(self._custom_definitions)
        sections: dict[str, list[FieldDefinition]] = {}
        for definition in active:
            sections.setdefault(definition.section, []).append(definition)
        for section, definitions in sections.items():
            group = QGroupBox(section.upper())
            layout = QFormLayout(group)
            layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            for definition in definitions:
                layout.addRow(f"{definition.display_label.upper()}:", self._create_custom_editor(definition))
            content_layout.addWidget(group)

    def _create_custom_editor(self, definition: FieldDefinition) -> QWidget:
        """Create a type-appropriate editor for one active custom field definition."""
        value = self._display_value(self._values.get(definition.storage_column))
        can_edit = self._can_edit and (self._is_admin or definition.editable_by_editor)
        if definition.data_type == "Multiline text":
            editor = QPlainTextEdit(value)
            editor.setMinimumHeight(90)
            editor.setReadOnly(not can_edit)
        elif definition.data_type == "Choice list":
            editor = QComboBox()
            editor.addItem("")
            editor.addItems(choice_values(definition))
            editor.setCurrentText(value)
            editor.setEnabled(can_edit)
        elif definition.data_type == "Boolean":
            editor = QComboBox()
            editor.addItems(["", "True", "False"])
            editor.setCurrentText(value)
            editor.setEnabled(can_edit)
        elif definition.data_type == "Date":
            editor = QDateEdit()
            minimum = QDate(1900, 1, 1)
            editor.setMinimumDate(minimum)
            editor.setSpecialValueText("")
            parsed = QDate.fromString(value, "yyyy-MM-dd")
            editor.setDate(parsed if parsed.isValid() else minimum)
            editor.setReadOnly(not can_edit)
        else:
            editor = QLineEdit(value)
            editor.setReadOnly(not can_edit)
        self._custom_editors[definition.field_id] = editor
        return editor

    def _definition_for_storage_column(self, column: object) -> FieldDefinition | None:
        """Return the definition that owns one stable Records storage column, if known."""
        return next((definition for definition in self._custom_definitions if definition.storage_column == column), None)

    def _custom_value(self, definition: FieldDefinition) -> str:
        """Read one custom control as the Excel-friendly value validated by the field service."""
        editor = self._custom_editors.get(definition.field_id)
        if editor is None:
            return self._display_value(self._values.get(definition.storage_column))
        if isinstance(editor, QPlainTextEdit):
            return editor.toPlainText()
        if isinstance(editor, QComboBox):
            return editor.currentText()
        if isinstance(editor, QDateEdit):
            return "" if editor.date() == editor.minimumDate() else editor.date().toString("yyyy-MM-dd")
        if isinstance(editor, QCheckBox):
            return "True" if editor.isChecked() else "False"
        return editor.text()

    def _title_for_record(self) -> str:
        """Return a meaningful title using the Name column when the workbook has one."""
        for column in self._columns:
            if str(column).casefold() == "name":
                name = self._display_value(self._values.get(column))
                if name:
                    return f"PERSON DETAILS - {name}"
        return "PERSON DETAILS"

    @staticmethod
    def _display_value(value: object) -> str:
        """Convert an empty Excel cell or scalar value into a safe editor string."""
        # Excel cells are scalar values; pandas represents blank values as NaN.
        try:
            return "" if value is None or value != value else str(value)
        except ValueError:
            return str(value)
