"""Excel-backed implementation of the UI repository contract for offline operation."""

from pathlib import Path

from models.person_fields import ADDITIONAL_INFORMATION_FIELDS, PHOTO_PATH_COLUMN
from models.workbook_state import WorkbookState
from models.user import UserRole
from services.auth_service import AuthError, AuthService
from services.custom_field_service import CustomFieldError, CustomFieldService
from services.excel_service import ExcelService, ExcelServiceError, ExportCancelledError
from services.photo_service import PhotoChange, PhotoService, PhotoServiceError
from utils.record_validation import RecordValidator

from repositories.repository import RepositoryError, RepositoryExportCancelledError


class LocalRepository:
    """Own all local Excel, photo, authentication, validation, and in-memory record state."""

    def __init__(self, auth_service: AuthService, settings: dict, data_root: Path, page_size: int = 250,
                 show_all_rows: bool = False, excel_service: ExcelService | None = None) -> None:
        """Create a local adapter using the existing services behind one UI-facing boundary."""
        self._auth = auth_service
        self._excel = excel_service or ExcelService()
        self._fields = CustomFieldService()
        self._photos = PhotoService(data_root, int(settings.get("max_photo_size_mb", 5)),
                                    int(settings.get("max_photo_dimension", 1600)), str(settings.get("photo_id_column", "")))
        self._state = WorkbookState(page_size=page_size, show_all_rows=show_all_rows)
        self._definitions = []
        self._definitions_dirty = False
        self._path: Path | None = None
        self._sheet_name = "Sheet1"
        self._photo_changes: dict[object, PhotoChange] = {}
        self._version = 0

    @property
    def path(self) -> Path | None:
        """Return the currently opened workbook path, if any."""
        return self._path

    @property
    def sheet_name(self) -> str:
        """Return the active Records worksheet name."""
        return self._sheet_name

    @property
    def is_dirty(self) -> bool:
        """Return whether Records or definitions contain unsaved changes."""
        return self._state.is_dirty or self._definitions_dirty

    @property
    def can_undo(self) -> bool:
        """Return whether one unsaved Records mutation can be undone."""
        return self._state.can_undo

    @property
    def has_columns(self) -> bool:
        """Return whether the active Records sheet has a usable header schema."""
        return self._state.has_columns

    @property
    def has_unique_columns(self) -> bool:
        """Return whether Records headers are unambiguous for field-based editing."""
        return self._state.has_unique_columns

    @property
    def columns(self) -> list[object]:
        """Return Records headers without exposing mutable repository state."""
        return self._state.frame.columns.tolist()

    @property
    def query(self) -> str:
        """Return the active all-column search phrase."""
        return self._state.query

    @property
    def record_count(self) -> int:
        """Return all loaded Records row count."""
        return len(self._state.frame)

    @property
    def filtered_count(self) -> int:
        """Return current all-column search result count."""
        return len(self._state.filtered_frame)

    def filtered_indexes(self):
        """Return source indexes in the active filter result for UI highlighting."""
        return set(self._state.filtered_frame.index)

    def authenticate(self, username: str, password: str):
        """Authenticate through the existing bcrypt-backed local account service."""
        return self._call(self._auth.authenticate, username, password)

    def logout(self) -> None:
        """End a local desktop session; local authentication has no reusable bearer token."""
        return None

    def workbook_exists(self, path: str | Path) -> bool:
        """Return whether a local workbook path is currently available to open."""
        return Path(path).is_file()

    def list_users(self):
        """Return locally managed user accounts through the repository boundary."""
        return self._call(self._auth.list_users)

    def add_user(self, username: str, password: str, role: UserRole) -> None:
        """Create a local user through the repository boundary."""
        self._call(self._auth.add_user, username, password, role)

    def set_user_role(self, username: str, role: UserRole, acting_username: str) -> None:
        """Update one local user's role through the repository boundary."""
        self._call(self._auth.set_role, username, role, acting_username)

    def delete_user(self, username: str, acting_username: str) -> None:
        """Delete one local user through the repository boundary."""
        self._call(self._auth.delete_user, username, acting_username)

    def change_password(self, username: str, current: str, new: str) -> None:
        """Change one local account password through the repository boundary."""
        self._call(self._auth.change_password, username, current, new)

    def open_workbook(self, path: str | Path) -> bool:
        """Load Records and FieldDefinitions, returning whether a safe schema migration was staged."""
        frame = self._call(self._excel.open_workbook, path)
        info = self._excel.workbook_info
        self._state.set_frame(frame)
        self._definitions = self._call(self._fields.load_definitions, path)
        self._definitions_dirty = False
        self._path, self._sheet_name = Path(path), info.sheet_name
        migrated = self._ensure_schema()
        self._photo_changes.clear()
        self._version += 1
        return migrated

    def refresh(self) -> bool:
        """Reload the currently opened workbook and return whether it required schema migration."""
        if self._path is None:
            raise RepositoryError("No workbook is open.")
        return self.open_workbook(self._path)

    def recover_from_disk(self) -> bool:
        """Discard uncommitted memory and staged photos by reloading the last saved workbook."""
        if self._path is None:
            raise RepositoryError("No workbook is open.")
        for change in self._photo_changes.values():
            self._photos.rollback(change)
        self._photo_changes.clear()
        return self.open_workbook(self._path)

    def ensure_metadata_columns(self, defaults: dict[object, object]) -> bool:
        """Safely append and initialize server-owned metadata columns in the active workbook."""
        if not self._state.has_columns:
            return False
        changed = self._state.ensure_column_values(defaults)
        if changed:
            self._version += 1
        return changed

    def save(self) -> Path:
        """Save Records and FieldDefinitions with the existing backup-aware Excel engine."""
        if self._path is None:
            raise RepositoryError("No workbook is open. Use Save As.")
        saved = self._call(self._excel.save, self._state.frame, self._path, self._sheet_name, self._definitions_for_save())
        self._state.mark_saved()
        self._definitions_dirty = False
        self._finalize_photo_changes()
        self._version += 1
        return saved

    def save_as(self, path: str | Path) -> Path:
        """Save the current Records and definitions to a new workbook path."""
        saved = self._call(self._excel.save_as, self._state.frame, path, self._sheet_name, self._definitions_for_save())
        self._path = saved
        self._state.mark_saved()
        self._definitions_dirty = False
        self._finalize_photo_changes()
        self._version += 1
        return saved

    def list_records(self):
        """Return a defensive copy of all currently loaded Records rows."""
        return self._state.frame.copy()

    def search_records(self, query: str):
        """Search every Records column and return the complete matching result."""
        self._state.search(query, self._excel.search_all_columns)
        return self._state.filtered_frame.copy()

    def visible_records(self):
        """Return the current sorted and paginated Records slice."""
        return self._state.visible_page()

    def get_record(self, record_id):
        """Return one defensive record mapping by its source DataFrame index."""
        try:
            return self._state.frame.loc[record_id].to_dict()
        except KeyError as error:
            raise RepositoryError("The selected record no longer exists.") from error

    def create_record(self, values: dict[object, object]) -> None:
        """Validate and add one in-memory Records row without writing Excel yet."""
        self._validate_record(values)
        self._state.add_record(values)
        self._version += 1

    def update_record(self, record_id, values: dict[object, object]) -> None:
        """Validate and update one in-memory Records row without writing Excel yet."""
        if PHOTO_PATH_COLUMN in values and PHOTO_PATH_COLUMN not in self._state.frame.columns:
            self._state.ensure_columns((PHOTO_PATH_COLUMN,))
        self._validate_record(values, record_id)
        self._state.update_record(record_id, values)
        self._version += 1

    def delete_record(self, record_id, remove_photo: bool = False) -> None:
        """Delete one in-memory Records row and optionally stage removal of its managed photo."""
        if remove_photo:
            self.remove_photo(record_id)
        self._state.delete_record(record_id)
        self._version += 1

    def undo(self) -> bool:
        """Undo the latest in-memory Records mutation."""
        changed = self._state.undo()
        if changed:
            self._version += 1
        return changed

    def sort_records(self, column: object) -> None:
        """Sort the current search result by one Records column."""
        self._state.sort_by_column(column)
        self._version += 1

    def set_page_size(self, choice: str) -> None:
        """Set repository pagination size or all-records mode."""
        self._state.set_page_size(choice)

    def set_current_page(self, page: int) -> None:
        """Set a bounded current page for repository pagination."""
        self._state.current_page = min(max(page, 1), self._state.page_count())

    def page_details(self) -> tuple[int, int, int, int]:
        """Return current page, total pages, filtered count, and effective page size."""
        return self._state.current_page, self._state.page_count(), len(self._state.filtered_frame), self._state.effective_page_size()

    def get_photo(self, record_id) -> bytes | None:
        """Return verified managed photo bytes for one record, never a filesystem path to the UI."""
        staged = self._photo_changes.get(record_id)
        if staged is not None:
            try:
                return staged.new_path.read_bytes() if staged.new_path is not None else None
            except OSError as error:
                raise RepositoryError("The staged profile photo could not be read.") from error
        record = self.get_record(record_id)
        try:
            path = self._photos.resolve_existing(record.get(PHOTO_PATH_COLUMN, ""))
            return path.read_bytes() if path else None
        except (PhotoServiceError, OSError) as error:
            raise RepositoryError(str(error)) from error

    def upload_photo(self, record_id, source: str | Path) -> str:
        """Stage a validated local photo replacement and return its portable PhotoPath value."""
        try:
            self.rollback_photo_change(record_id)
            record_id_text = self._photos.resolve_record_id(self._state.frame, record_id)
            current = self.get_record(record_id).get(PHOTO_PATH_COLUMN, "")
            change = self._photos.stage_replacement(source, record_id_text, current)
            self._photo_changes[record_id] = change
            return change.relative_path
        except PhotoServiceError as error:
            raise RepositoryError(str(error)) from error

    def remove_photo(self, record_id) -> str:
        """Stage managed photo removal and return the empty PhotoPath value."""
        try:
            self.rollback_photo_change(record_id)
            change = self._photos.stage_removal(self.get_record(record_id).get(PHOTO_PATH_COLUMN, ""))
            self._photo_changes[record_id] = change
            return ""
        except PhotoServiceError as error:
            raise RepositoryError(str(error)) from error

    def rollback_photo_change(self, record_id) -> None:
        """Restore a staged photo operation when the details dialog is cancelled."""
        self._photos.rollback(self._photo_changes.pop(record_id, None))

    def list_field_definitions(self):
        """Return managed custom definitions in their display order."""
        return self._fields.sort_definitions(self._definitions)

    def create_field_definition(self, values: dict[str, object], created_by: str):
        """Create a definition and append its stable storage column to Records."""
        definition = self._call(self._fields.create_definition, self._definitions, values, created_by)
        self._definitions.append(definition)
        self._definitions_dirty = True
        self._ensure_schema()
        self._version += 1
        return definition

    def update_field_definition(self, definition, values: dict[str, object]):
        """Update one definition without modifying its FieldId-backed Records storage column."""
        complete_values = {
            "FieldName": definition.field_name,
            "DisplayLabel": definition.display_label,
            "DataType": definition.data_type,
            "Section": definition.section,
            "DisplayOrder": definition.display_order,
            "Required": definition.required,
            "Active": definition.active,
            "EditableByEditor": definition.editable_by_editor,
            "Choices": definition.choices,
        }
        complete_values.update(values)
        updated = self._call(self._fields.update_definition, self._definitions, definition, complete_values)
        self._definitions[self._definitions.index(definition)] = updated
        self._definitions_dirty = True
        self._version += 1
        return updated

    def delete_field_definition(self, definition) -> bool:
        """Delete unused definitions or soft-delete definitions that already have Records values."""
        soft_deleted = self._fields.has_values(self._state.frame, definition)
        if soft_deleted:
            from dataclasses import replace
            self._definitions[self._definitions.index(definition)] = replace(definition, active=False)
        else:
            self._definitions.remove(definition)
        self._definitions_dirty = True
        self._version += 1
        return soft_deleted

    def export_records(self, records, path: str | Path, sheet_name: str, progress_callback=None) -> Path:
        """Export supplied Records data through the existing Excel-only export engine."""
        try:
            return self._excel.export(records, path, sheet_name, progress_callback)
        except ExportCancelledError as error:
            raise RepositoryExportCancelledError(str(error)) from error
        except ExcelServiceError as error:
            raise RepositoryError(str(error)) from error

    def get_data_version(self) -> int:
        """Return a monotonically increasing local change version for future client refresh checks."""
        return self._version

    def _ensure_schema(self) -> bool:
        """Append fixed and FieldId-derived storage columns without reordering existing data."""
        if not self._state.has_columns:
            return False
        return self._state.ensure_columns((*ADDITIONAL_INFORMATION_FIELDS, *self._fields.storage_columns(self._definitions)))

    def _validate_record(self, values, exclude_index=None) -> None:
        """Apply duplicate and active custom-field validation outside all GUI modules."""
        error = RecordValidator.validate(self._state.frame, values, exclude_index)
        if error:
            raise RepositoryError(error)
        for definition in self._fields.active_definitions(self._definitions):
            error = self._fields.validate_value(definition, values.get(definition.storage_column, ""))
            if error:
                raise RepositoryError(error)

    def _commit_photo_change(self, record_id) -> None:
        """Finalize the archived previous photo after its new PhotoPath becomes part of a record update."""
        self._photos.finalize(self._photo_changes.pop(record_id, None))

    def _finalize_photo_changes(self) -> None:
        """Finalize any remaining photo archives after a successful workbook save boundary."""
        for change in self._photo_changes.values():
            self._photos.finalize(change)
        self._photo_changes.clear()

    def _definitions_for_save(self):
        """Return definition data only for workbooks that already use or changed custom fields."""
        return self._fields.definitions_frame(self._definitions) if self._definitions or self._definitions_dirty else None

    @staticmethod
    def _call(operation, *args):
        """Translate service exceptions into the repository's stable UI-facing error type."""
        try:
            return operation(*args)
        except (AuthError, CustomFieldError, ExcelServiceError, PhotoServiceError, ValueError) as error:
            raise RepositoryError(str(error)) from error
