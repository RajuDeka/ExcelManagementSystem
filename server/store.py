"""Authoritative in-memory workbook store used only by the LAN server."""

from contextlib import suppress
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Callable
from uuid import uuid4

from models.person_fields import (LAST_MODIFIED_AT_COLUMN, LAST_MODIFIED_BY_COLUMN, PHOTO_PATH_COLUMN,
                                  INTERNAL_RECORD_ID_COLUMN, RECORD_METADATA_COLUMNS, RECORD_VERSION_COLUMN)
from models.user import UserRole
from repositories.local_repository import LocalRepository
from repositories.repository import RepositoryError
from server.atomic_excel import AtomicExcelService
from server.config import ServerConfig
from services.auth_service import AuthService
from services.settings_service import SettingsService


class ServerStore:
    """Serialize all authoritative Excel mutations and maintain auditable committed in-memory state."""

    def __init__(self, config: ServerConfig, logger: logging.Logger) -> None:
        """Open the configured workbook and construct the server-only repository boundary."""
        self._config = config
        self._logger = logger
        self._lock = threading.RLock()
        self._client_computer = ContextVar("audit_client_computer", default="")
        config.data_root.mkdir(parents=True, exist_ok=True)
        settings = SettingsService(config.data_root / "config.json").load()
        self._auth = AuthService(config.data_root / "users.json")
        if not self._auth.list_users():
            raise RepositoryError("No server administrator is configured. Run 'python -m server.setup_admin' on the server PC first.")
        self._repository = LocalRepository(self._auth, settings, config.data_root, excel_service=AtomicExcelService())
        if not config.workbook_path.is_file():
            raise RepositoryError("The configured server workbook does not exist.")
        self._repository.open_workbook(config.workbook_path)
        self._audit_path = config.data_root / "audit" / "events.jsonl"
        self._audit_path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate_record_metadata()

    def authenticate(self, username: str, password: str):
        """Authenticate an existing bcrypt-backed server user."""
        with self._lock:
            return self._repository.authenticate(username, password)

    def current_user(self, username: str):
        """Return the current server-side account so changed roles take effect immediately."""
        with self._lock:
            return next((user for user in self._repository.list_users()
                         if user.username.casefold() == username.casefold()), None)

    def set_client_computer(self, value: str) -> None:
        """Associate a bounded client computer name with the current server request audit context."""
        self._client_computer.set(str(value).strip()[:128])

    def list_records(self, query: str = ""):
        """Return all matching records from the current committed in-memory workbook."""
        with self._lock:
            frame = self._repository.search_records(query) if query else self._repository.list_records()
            return self._records(frame)

    def get_record(self, record_id: str) -> dict:
        """Return one record by its current source row identifier."""
        with self._lock:
            return self._serialise_record(self._repository.get_record(self._index(record_id)), record_id)

    def create_record(self, values: dict, actor: str) -> None:
        """Create and immediately commit a record under the exclusive write lock."""
        def operation() -> dict:
            record = self._without_metadata(values)
            record.update(self._new_metadata(actor, 1))
            record_id = uuid4().hex
            record[INTERNAL_RECORD_ID_COLUMN] = record_id
            self._repository.create_record(record)
            return self._audit_change(record_id, record, {})
        self._write(actor, "record_created", operation)

    def update_record(self, record_id: str, values: dict, record_version: int, actor: str) -> None:
        """Update and immediately commit a record under the exclusive write lock."""
        def operation() -> dict:
            index = self._index(record_id)
            current = self._repository.get_record(index)
            stored_version = self._record_version(current)
            if record_version != stored_version:
                raise RecordConflictError(self._serialise_record(current, index), stored_version)
            record = self._without_metadata(values)
            record[INTERNAL_RECORD_ID_COLUMN] = current[INTERNAL_RECORD_ID_COLUMN]
            record.update(self._new_metadata(actor, stored_version + 1))
            self._repository.update_record(index, record)
            return self._audit_change(record_id, record, current)
        self._write(actor, "record_updated", operation, failure_details={"record_id": str(record_id)})

    def delete_record(self, record_id: str, remove_photo: bool, record_version: int, actor: str) -> None:
        """Delete and immediately commit a record and optional managed photo."""
        def operation() -> dict:
            index = self._index(record_id)
            current = self._repository.get_record(index)
            stored_version = self._record_version(current)
            if record_version != stored_version:
                raise RecordConflictError(self._serialise_record(current, index), stored_version)
            self._repository.delete_record(index, remove_photo)
            return {"record_id": str(record_id), "changed_fields": ["Record deleted"], "old_value": self._visible_values(current), "new_value": None}
        self._write(actor, "record_deleted", operation, failure_details={"record_id": str(record_id)})

    def get_photo(self, record_id: str) -> bytes | None:
        """Return validated profile image bytes without exposing server file paths."""
        with self._lock:
            return self._repository.get_photo(self._index(record_id))

    def upload_photo(self, record_id: str, source: Path, record_version: int, actor: str) -> None:
        """Store a validated image and atomically commit its relative PhotoPath reference."""
        with self._lock:
            existing = self._repository.get_record(self._index(record_id))
            event = "photo_replaced" if existing.get(PHOTO_PATH_COLUMN) else "photo_uploaded"

        def operation() -> dict:
            index = self._index(record_id)
            values = self._repository.get_record(index)
            stored_version = self._record_version(values)
            if record_version != stored_version:
                raise RecordConflictError(self._serialise_record(values, index), stored_version)
            old_photo = values.get(PHOTO_PATH_COLUMN, "")
            values[PHOTO_PATH_COLUMN] = self._repository.upload_photo(index, source)
            values.update(self._new_metadata(actor, stored_version + 1))
            self._repository.update_record(index, values)
            return {"record_id": str(record_id), "changed_fields": [PHOTO_PATH_COLUMN],
                    "old_value": {PHOTO_PATH_COLUMN: "managed server image" if old_photo else ""},
                    "new_value": {PHOTO_PATH_COLUMN: "managed server image"}}
        self._write(actor, event, operation, failure_details={"record_id": str(record_id)})

    def remove_photo(self, record_id: str, record_version: int, actor: str) -> None:
        """Clear a profile image reference and commit its managed-file removal."""
        def operation() -> dict:
            index = self._index(record_id)
            values = self._repository.get_record(index)
            stored_version = self._record_version(values)
            if record_version != stored_version:
                raise RecordConflictError(self._serialise_record(values, index), stored_version)
            values[PHOTO_PATH_COLUMN] = self._repository.remove_photo(index)
            values.update(self._new_metadata(actor, stored_version + 1))
            self._repository.update_record(index, values)
            return {"record_id": str(record_id), "changed_fields": [PHOTO_PATH_COLUMN],
                    "old_value": {PHOTO_PATH_COLUMN: "managed server image"}, "new_value": {PHOTO_PATH_COLUMN: ""}}
        self._write(actor, "photo_removed", operation, failure_details={"record_id": str(record_id)})

    def list_field_definitions(self):
        """Return custom field definitions as API-safe dictionaries."""
        with self._lock:
            return [self._definition(item) for item in self._repository.list_field_definitions()]

    def create_field_definition(self, values: dict, actor: str) -> dict:
        """Create and persist a custom field definition as an administrator action."""
        result = self._write(actor, "field_definition_created",
                             lambda: self._repository.create_field_definition(values, actor),
                             lambda item: {"record_id": item.field_id, "changed_fields": ["FieldDefinition"],
                                           "old_value": None, "new_value": self._definition(item)})
        return self._definition(result)

    def update_field_definition(self, field_id: str, values: dict, actor: str) -> dict:
        """Update and persist one custom definition while preserving its stable storage ID."""
        definition = self._field(field_id)
        old_definition = self._definition(definition)
        result = self._write(actor, "field_definition_updated",
                             lambda: self._repository.update_field_definition(definition, values),
                             lambda item: self._definition_change(field_id, self._definition(item), old_definition),
                             {"record_id": field_id})
        return self._definition(result)

    def delete_field_definition(self, field_id: str, actor: str) -> bool:
        """Delete or soft-disable one custom definition and commit the workbook change."""
        definition = self._field(field_id)
        old_definition = self._definition(definition)
        return self._write(actor, "field_definition_deleted", lambda: self._repository.delete_field_definition(definition),
                           lambda _result: {"record_id": field_id, "changed_fields": ["FieldDefinition"],
                                            "old_value": old_definition, "new_value": {"active": False}},
                           {"record_id": field_id})

    def export_records(self, query: str, filename: str, actor: str) -> Path:
        """Export matching records to the server-controlled exports directory."""
        safe_name = self._safe_export_name(filename)
        with self._lock:
            try:
                frame = self._repository.search_records(query) if query else self._repository.list_records()
                destination = self._config.data_root / "exports" / safe_name
                destination.parent.mkdir(parents=True, exist_ok=True)
                exported = self._repository.export_records(frame, destination, "Export")
            except Exception as error:
                self._audit(actor, "records_exported", {"success": False, "filename": safe_name, "error": str(error)})
                raise
            self._audit(actor, "records_exported", {"success": True, "filename": safe_name, "rows": len(frame)})
            return exported

    def data_version(self) -> int:
        """Return the monotonically increasing version of the in-memory workbook state."""
        with self._lock:
            return self._repository.get_data_version()

    def list_audit(self, username: str = "", action: str = "", record_id: str = "", limit: int = 500) -> list[dict]:
        """Return filtered server-owned audit entries without exposing credentials, tokens, or image bytes."""
        limit = min(max(int(limit), 1), 2000)
        lines: list[str] = []
        try:
            # Include rotated files so an administrator can still investigate older events.
            for audit_file in sorted(self._audit_path.parent.glob("events*.jsonl"), key=lambda item: item.stat().st_mtime):
                lines.extend(audit_file.read_text(encoding="utf-8").splitlines())
        except OSError as error:
            self._logger.exception("audit_read_failed")
            raise RepositoryError("Audit history could not be read from central storage.") from error
        entries = []
        for line in reversed(lines):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if username and entry.get("username", "").casefold() != username.casefold():
                continue
            if action and entry.get("action", "").casefold() != action.casefold():
                continue
            if record_id and str(entry.get("record_id", "")) != record_id:
                continue
            entries.append(entry)
            if len(entries) >= limit:
                break
        return entries

    @property
    def maximum_photo_upload_bytes(self) -> int:
        """Return the configured upload limit used to bound HTTP request reads."""
        return self._repository._photos._max_upload_bytes

    @property
    def temporary_directory(self) -> Path:
        """Return the server-owned directory for short-lived validated upload files."""
        return self._config.data_root

    def change_password(self, username: str, current: str, new: str, actor: str) -> None:
        """Change a user's password through the existing bcrypt authentication service."""
        self._audit_direct(actor, "password_changed", lambda: self._repository.change_password(username, current, new),
                           {"account_username": username})

    def list_users(self):
        """Return usernames and roles without exposing bcrypt password hashes."""
        with self._lock:
            return [{"username": user.username, "role": user.role.value} for user in self._repository.list_users()]

    def add_user(self, username: str, password: str, role: UserRole, actor: str) -> None:
        """Add a bcrypt-backed user as an administrator action."""
        self._audit_direct(actor, "user_created", lambda: self._repository.add_user(username, password, role),
                           {"account_username": username, "role": role.value})

    def set_user_role(self, username: str, role: UserRole, actor: str) -> None:
        """Set a user role while retaining existing AuthService safeguards."""
        self._audit_direct(actor, "user_role_updated", lambda: self._repository.set_user_role(username, role, actor),
                           {"account_username": username, "role": role.value})

    def delete_user(self, username: str, actor: str) -> None:
        """Delete a user while retaining last-admin protections."""
        self._audit_direct(actor, "user_deleted", lambda: self._repository.delete_user(username, actor),
                           {"account_username": username})

    def _write(self, actor: str, event: str, operation: Callable, audit_details: Callable | None = None,
               failure_details: dict | None = None):
        """Run a mutation, atomically save it, and reload last committed data on failure."""
        with self._lock:
            try:
                result = operation()
                self._repository.save()
            except Exception as error:
                with suppress(Exception):
                    self._repository.recover_from_disk()
                self._logger.exception("workbook_write_failed")
                self._audit(actor, event, {"success": False, "error": str(error), **(failure_details or {})})
                raise
            details = audit_details(result) if audit_details else (result if isinstance(result, dict) else {})
            self._audit(actor, event, {"success": True, "data_version": self._repository.get_data_version(), **details})
            return result

    def _audit_direct(self, actor: str, event: str, operation: Callable, details: dict) -> object:
        """Audit a non-workbook business operation without ever recording its credential inputs."""
        with self._lock:
            try:
                result = operation()
            except Exception as error:
                self._audit(actor, event, {"success": False, "error": str(error), **details})
                raise
            self._audit(actor, event, {"success": True, **details})
            return result

    def _migrate_record_metadata(self) -> None:
        """Add server metadata to older workbooks and commit the one-time migration atomically."""
        defaults = self._new_metadata("System Migration", 1)
        defaults[INTERNAL_RECORD_ID_COLUMN] = ""
        changed = self._repository.ensure_metadata_columns(defaults)
        assigned_ids: set[str] = set()
        for index, row in self._repository.list_records().iterrows():
            values = row.to_dict()
            record_id = str(values.get(INTERNAL_RECORD_ID_COLUMN, "")).strip()
            if not record_id or record_id in assigned_ids:
                values[INTERNAL_RECORD_ID_COLUMN] = uuid4().hex
                self._repository.update_record(index, values)
                changed = True
            assigned_ids.add(str(values[INTERNAL_RECORD_ID_COLUMN]))
        if not changed:
            return
        try:
            self._repository.save()
            self._audit("System Migration", "record_metadata_migrated", {"data_version": self._repository.get_data_version()})
        except Exception:
            with suppress(Exception):
                self._repository.recover_from_disk()
            raise RepositoryError("The workbook metadata upgrade could not be saved. Its previous version was kept.") from None

    def _index(self, record_id: str):
        """Resolve an API record identifier to the retained source DataFrame index."""
        for index, row in self._repository.list_records().iterrows():
            if str(row.get(INTERNAL_RECORD_ID_COLUMN, "")) == str(record_id):
                return index
        raise RepositoryError("The selected record no longer exists.")

    def _field(self, field_id: str):
        """Find one field definition by its immutable FieldId."""
        for definition in self._repository.list_field_definitions():
            if definition.field_id == field_id:
                return definition
        raise RepositoryError("The requested custom field does not exist.")

    @staticmethod
    def _records(frame) -> list[dict]:
        """Convert DataFrame rows to JSON-safe record envelopes."""
        return [ServerStore._serialise_record(row.to_dict(), row.get(INTERNAL_RECORD_ID_COLUMN, index))
                for index, row in frame.iterrows()]

    @staticmethod
    def _serialise_record(values: dict, record_id) -> dict:
        """Provide a stable API envelope while preserving arbitrary Excel column names."""
        metadata = {column: ServerStore._value(values.get(column)) for column in RECORD_METADATA_COLUMNS}
        visible_values = {str(key): ServerStore._value(value) for key, value in values.items() if key not in RECORD_METADATA_COLUMNS}
        return {"record_id": str(record_id), "record_version": ServerStore._record_version(values),
                "last_modified_at": metadata[LAST_MODIFIED_AT_COLUMN], "last_modified_by": metadata[LAST_MODIFIED_BY_COLUMN],
                "values": visible_values}

    @staticmethod
    def _record_version(values: dict) -> int:
        """Read one stored metadata version and fail safely if a workbook is malformed."""
        try:
            version = int(values.get(RECORD_VERSION_COLUMN, 0))
        except (TypeError, ValueError) as error:
            raise RepositoryError("A record has an invalid RecordVersion. Restore the workbook from backup.") from error
        if version < 1:
            raise RepositoryError("A record has an invalid RecordVersion. Restore the workbook from backup.")
        return version

    @staticmethod
    def _without_metadata(values: dict) -> dict:
        """Prevent callers from directly setting server-owned record metadata columns."""
        return {key: value for key, value in values.items() if key not in RECORD_METADATA_COLUMNS}

    @staticmethod
    def _new_metadata(actor: str, version: int) -> dict:
        """Create immutable server-owned metadata for one committed record state."""
        return {RECORD_VERSION_COLUMN: version, LAST_MODIFIED_AT_COLUMN: datetime.now(timezone.utc).isoformat(),
                LAST_MODIFIED_BY_COLUMN: actor}

    @staticmethod
    def _value(value):
        """Convert pandas/NumPy values to JSON-safe primitives without leaking NaN values."""
        if value is None:
            return None
        try:
            if value != value:
                return None
        except ValueError:
            return str(value)
        if hasattr(value, "isoformat"):
            return value.isoformat()
        if hasattr(value, "item"):
            try:
                return value.item()
            except ValueError:
                return str(value)
        return value

    @staticmethod
    def _definition(item) -> dict:
        """Serialize a FieldDefinition without making the Pydantic API depend on service internals."""
        return {"field_id": item.field_id, "field_name": item.field_name, "display_label": item.display_label,
                "data_type": item.data_type, "section": item.section, "display_order": item.display_order,
                "required": item.required, "active": item.active, "editable_by_editor": item.editable_by_editor,
                "created_at": item.created_at, "created_by": item.created_by, "choices": item.choices}

    @staticmethod
    def _visible_values(values: dict) -> dict:
        """Return audit-safe record values excluding mutable server metadata."""
        return {str(key): ServerStore._value(value) for key, value in values.items() if key not in RECORD_METADATA_COLUMNS}

    @staticmethod
    def _audit_change(record_id, new_values: dict, old_values: dict) -> dict:
        """Describe changed business fields as compact old/new mappings for the central audit trail."""
        old, new = ServerStore._visible_values(old_values), ServerStore._visible_values(new_values)
        fields = [key for key in new if old.get(key) != new.get(key)]
        return {"record_id": str(record_id), "changed_fields": fields,
                "old_value": {key: old.get(key) for key in fields}, "new_value": {key: new.get(key) for key in fields}}

    @staticmethod
    def _definition_change(field_id: str, new_values: dict, old_values: dict) -> dict:
        """Describe an administrator's custom-field definition change without altering stored field values."""
        fields = [key for key in new_values if new_values.get(key) != old_values.get(key)]
        return {"record_id": field_id, "changed_fields": fields,
                "old_value": {key: old_values.get(key) for key in fields},
                "new_value": {key: new_values.get(key) for key in fields}}

    @staticmethod
    def _safe_export_name(filename: str) -> str:
        """Validate an export filename and prevent writes outside the server exports directory."""
        path = Path(filename)
        if not filename or path.name != filename or path.suffix.casefold() != ".xlsx":
            raise RepositoryError("Export filename must be a simple .xlsx filename.")
        return path.name

    def _audit(self, actor: str, event: str, details: dict) -> None:
        """Append a rotated JSON-line central audit entry without sensitive credentials or image content."""
        entry = {"timestamp": datetime.now(timezone.utc).isoformat(), "username": actor,
                 "client_computer": self._client_computer.get(), "action": event, **details}
        try:
            if self._audit_path.exists() and self._audit_path.stat().st_size >= 5 * 1024 * 1024:
                rotated = self._audit_path.with_name(f"events_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl")
                self._audit_path.replace(rotated)
            with self._audit_path.open("a", encoding="utf-8") as audit_file:
                audit_file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            self._logger.exception("audit_write_failed")


class RecordConflictError(RepositoryError):
    """Signals an optimistic-concurrency conflict and retains the latest server record for reloading."""

    def __init__(self, latest_record: dict, stored_version: int) -> None:
        """Describe the conflicting version without accepting a last-write-wins update."""
        super().__init__("This record was changed by another user. Reload the latest record and try again.")
        self.latest_record = latest_record
        self.stored_version = stored_version
