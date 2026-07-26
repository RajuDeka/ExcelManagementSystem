"""FastAPI-backed repository adapter for trusted LAN desktop clients."""

import json
import platform
from pathlib import Path
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import pandas as pd

from models.field_definition import FieldDefinition
from models.user import User, UserRole
from models.workbook_state import WorkbookState
from repositories.repository import RepositoryError


class ServerUnavailableError(RepositoryError):
    """Raised when the configured LAN server cannot be contacted after bounded retries."""


class RemotePermissionError(RepositoryError):
    """Raised when the server rejects an operation for the authenticated role."""


class RemoteRecordConflictError(RepositoryError):
    """Raised for HTTP 409 with the server's latest record available for reload."""

    def __init__(self, message: str, latest_record: dict | None = None) -> None:
        """Retain conflict data without accepting a stale last-write-wins update."""
        super().__init__(message)
        self.latest_record = latest_record


class ApiClient:
    """Stdlib HTTP client with session-only bearer token, timeout, and retry handling."""

    def __init__(self, server_url: str, timeout_seconds: float = 4.0, retries: int = 1) -> None:
        """Configure the LAN server origin and bounded retry policy."""
        self._base_url = server_url.rstrip("/")
        self._timeout = max(float(timeout_seconds), 0.5)
        self._retries = max(int(retries), 0)
        self._token: str | None = None

    def set_token(self, token: str | None) -> None:
        """Keep a bearer token only in process memory for the active application session."""
        self._token = token

    def request(self, method: str, path: str, payload: dict | None = None, body: bytes | None = None,
                headers: dict[str, str] | None = None) -> tuple[dict | bytes, dict[str, str]]:
        """Issue one request and translate network and HTTP failures to friendly errors."""
        if not self._base_url:
            raise ServerUnavailableError("Server URL is not configured. Set server_url in config.json.")
        if not self._base_url.startswith(("http://", "https://")):
            raise ServerUnavailableError("Server URL must start with http:// or https://.")
        request_headers = {"Accept": "application/json", "X-Client-Computer": platform.node()[:128], **(headers or {})}
        data = body
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        if self._token:
            request_headers["Authorization"] = f"Bearer {self._token}"
        last_error = None
        for attempt in range(self._retries + 1):
            try:
                request = Request(f"{self._base_url}{path}", data=data, headers=request_headers, method=method)
                with urlopen(request, timeout=self._timeout) as response:
                    raw = response.read()
                    result = json.loads(raw.decode("utf-8")) if response.headers.get_content_type() == "application/json" else raw
                    return result, dict(response.headers.items())
            except HTTPError as error:
                self._raise_http_error(error)
            except (URLError, TimeoutError, OSError) as error:
                last_error = error
                if attempt < self._retries:
                    time.sleep(0.15 * (attempt + 1))
        raise ServerUnavailableError("Server unavailable. Check that the server PC is on and connected to the LAN.") from last_error

    @staticmethod
    def _raise_http_error(error: HTTPError) -> None:
        """Map structured FastAPI errors to friendly repository exceptions."""
        try:
            payload = json.loads(error.read().decode("utf-8"))
            detail = payload.get("error") or payload.get("detail") or {}
            message = detail.get("message", "The server rejected this request.") if isinstance(detail, dict) else str(detail)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            detail, message = {}, "The server rejected this request."
        if error.code == 401:
            raise RemotePermissionError("Your session has expired. Sign in again.") from error
        if error.code == 403:
            raise RemotePermissionError(message) from error
        if error.code == 404:
            raise RepositoryError(message or "The requested record was not found on the server.") from error
        if error.code == 409:
            raise RemoteRecordConflictError(message, detail.get("latest_record") if isinstance(detail, dict) else None) from error
        if error.code >= 500:
            raise ServerUnavailableError("Server unavailable. The server PC could not complete the request.") from error
        raise RepositoryError(message) from error


class RemoteRepository:
    """Implements UI data access through the LAN API while caching current view data."""

    is_remote = True

    def __init__(self, settings: dict) -> None:
        """Create a session-only client using configurable LAN address, timeout, and retries."""
        self._client = ApiClient(str(settings.get("server_url", "")),
                                 float(settings.get("server_timeout_seconds", 4)), int(settings.get("server_retries", 1)))
        choice = str(settings.get("page_size", 250))
        self._state = WorkbookState(page_size=int(choice) if choice in {"100", "250", "500", "1000"} else 250,
                                    show_all_rows=choice == "All")
        self._versions: dict[object, int] = {}
        self._photo_cache: dict[tuple[str, int], bytes | None] = {}
        self._definitions: list[FieldDefinition] = []
        self._data_version = 0
        self._path = Path("LAN Server")

    @property
    def path(self) -> Path:
        """Return a logical server label without exposing the authoritative workbook path."""
        return self._path

    @property
    def is_dirty(self) -> bool:
        """Return false because server mutations are immediately committed."""
        return False

    @property
    def can_undo(self) -> bool:
        """Return false because committed shared changes cannot use local undo safely."""
        return False

    @property
    def has_columns(self) -> bool:
        """Return whether cached server data has a usable schema."""
        return self._state.has_columns

    @property
    def has_unique_columns(self) -> bool:
        """Return whether cached visible column headers are unambiguous."""
        return self._state.has_unique_columns

    @property
    def columns(self) -> list[object]:
        """Return cached visible server record columns."""
        return self._state.frame.columns.tolist()

    @property
    def query(self) -> str:
        """Return active cached query."""
        return self._state.query

    @property
    def record_count(self) -> int:
        """Return cached total record count."""
        return len(self._state.frame)

    @property
    def filtered_count(self) -> int:
        """Return cached filtered record count."""
        return len(self._state.filtered_frame)

    def authenticate(self, username: str, password: str) -> User | None:
        """Authenticate over the LAN and retain only the bearer token in process memory."""
        payload, _ = self._client.request("POST", "/auth/login", {"username": username, "password": password})
        self._client.set_token(str(payload["access_token"]))
        return User(str(payload["username"]), "", UserRole(str(payload["role"])))

    def logout(self) -> None:
        """Invalidate the active server token and clear all in-memory session state even if the server is offline."""
        try:
            self._client.request("POST", "/auth/logout")
        finally:
            self._client.set_token(None)
            self._versions.clear()
            self._photo_cache.clear()

    def refresh(self) -> bool:
        """Load current records and custom definitions from the server into the local view cache."""
        query = self._state.query
        records, _ = (self._client.request("POST", "/records/search", {"query": query}) if query
                      else self._client.request("GET", "/records"))
        definitions, _ = self._client.request("GET", "/field-definitions")
        self._load_records(records, query)
        self._definitions = [self._definition(item) for item in definitions.get("field_definitions", [])]
        self._data_version = int(records.get("data_version", self._data_version))
        return False

    def workbook_exists(self, path: str | Path) -> bool:
        """Return false because server mode never opens a client-selected authoritative workbook."""
        return False

    def open_workbook(self, path: str | Path) -> bool:
        """Reject local workbook opening while the configured production mode is server-backed."""
        raise RepositoryError("This client is in server mode. The server controls the Excel workbook.")

    def save(self) -> Path:
        """Explain that successful server mutations are already persisted centrally."""
        raise RepositoryError("Server mode saves changes immediately on the server.")

    def save_as(self, path: str | Path) -> Path:
        """Reject Save As because it would create an unauthorized client-side master workbook."""
        raise RepositoryError("Server mode does not allow Save As. Use Export to create a copy.")

    def undo(self) -> bool:
        """Return false because shared server changes cannot use unsafe local undo."""
        return False

    def list_users(self):
        """Return server-managed account summaries without password hashes."""
        payload, _ = self._client.request("GET", "/auth/users")
        return [User(str(item["username"]), "", UserRole(str(item["role"]))) for item in payload["users"]]

    def add_user(self, username: str, password: str, role: UserRole) -> None:
        """Create a user through server-enforced administrator permissions."""
        self._client.request("POST", "/auth/users", {"username": username, "password": password, "role": role.value})

    def set_user_role(self, username: str, role: UserRole, acting_username: str) -> None:
        """Change a role through server-side administrator validation."""
        self._client.request("PATCH", f"/auth/users/{username}/role", {"role": role.value})

    def delete_user(self, username: str, acting_username: str) -> None:
        """Delete a user through server-side safeguards."""
        self._client.request("DELETE", f"/auth/users/{username}")

    def change_password(self, username: str, current: str, new: str) -> None:
        """Change only the authenticated server account password without storing credentials locally."""
        self._client.request("POST", "/auth/change-password", {"current_password": current, "new_password": new})

    def list_audit(self, username: str = "", action: str = "", record_id: str = "", limit: int = 500) -> list[dict]:
        """Retrieve filtered central audit history; server authorization limits this to Admin accounts."""
        from urllib.parse import urlencode
        query = urlencode({"username": username, "action": action, "record_id": record_id, "limit": limit})
        payload, _ = self._client.request("GET", f"/audit?{query}")
        return list(payload["entries"])

    def export_audit(self, path: str | Path, username: str = "", action: str = "", record_id: str = "") -> Path:
        """Export administrator-visible audit history to a local Excel file without touching server business storage."""
        destination = Path(path)
        if destination.suffix.casefold() != ".xlsx":
            raise RepositoryError("Audit export filename must end with .xlsx.")
        entries = self.list_audit(username, action, record_id, 2000)
        try:
            pd.DataFrame(entries).to_excel(destination, index=False, sheet_name="Audit History")
        except OSError as error:
            raise RepositoryError("Audit history could not be exported to that location.") from error
        return destination

    def list_records(self):
        """Return a defensive copy of cached server records."""
        return self._state.frame.copy()

    def search_records(self, query: str):
        """Search all server columns and replace the cached result view."""
        payload, _ = self._client.request("POST", "/records/search", {"query": query})
        self._load_records(payload, query)
        self._data_version = int(payload.get("data_version", self._data_version))
        return self._state.filtered_frame.copy()

    def get_record(self, record_id):
        """Fetch a current record and retain its original version for the next mutation."""
        payload, _ = self._client.request("GET", f"/records/{record_id}")
        record = payload["record"]
        self._remember_record(record)
        return dict(record["values"])

    def create_record(self, values: dict[object, object]) -> None:
        """Create an immediately committed server record with server-owned metadata."""
        payload, _ = self._client.request("POST", "/records", {"values": self._json_values(values), "expected_version": self._data_version})
        self._data_version = int(payload["data_version"])
        self.refresh()

    def update_record(self, record_id, values: dict[object, object]) -> None:
        """Update using cached RecordVersion and surface conflicts instead of last-write-wins."""
        payload, _ = self._client.request("PUT", f"/records/{record_id}",
                                          {"values": self._json_values(values), "record_version": self._version_for(record_id)})
        self._data_version = int(payload["data_version"])
        self.refresh()

    def delete_record(self, record_id, remove_photo: bool = False) -> None:
        """Delete using cached RecordVersion and optional server-managed photo removal."""
        payload, _ = self._client.request("DELETE", f"/records/{record_id}",
                                          {"remove_photo": remove_photo, "record_version": self._version_for(record_id)})
        self._data_version = int(payload["data_version"])
        self.refresh()

    def get_photo(self, record_id) -> bytes | None:
        """Download validated photo bytes without exposing server file paths."""
        key = (str(record_id), self._version_for(record_id))
        if key in self._photo_cache:
            return self._photo_cache[key]
        try:
            payload, _ = self._client.request("GET", f"/records/{record_id}/photo")
            image = payload if isinstance(payload, bytes) else None
            self._photo_cache[key] = image
            return image
        except RepositoryError as error:
            if "no profile photo" in str(error).casefold():
                self._photo_cache[key] = None
                return None
            raise

    def upload_photo(self, record_id, source: str | Path) -> str:
        """Upload one image by multipart request; server validates and commits PhotoPath."""
        source_path = Path(source)
        try:
            content = source_path.read_bytes()
        except OSError as error:
            raise RepositoryError("The selected image file could not be read.") from error
        boundary = f"----ExcelManagement{uuid4().hex}"
        content_type = "image/png" if source_path.suffix.casefold() == ".png" else "image/jpeg"
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{source_path.name}\"\r\n"
                f"Content-Type: {content_type}\r\n\r\n").encode("utf-8")
        body = head + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
        payload, _ = self._client.request("POST", f"/records/{record_id}/photo?record_version={self._version_for(record_id)}",
                                          body=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        self._invalidate_photo_cache(record_id)
        self._data_version = int(payload["data_version"])
        self.refresh()
        return self.get_record(record_id).get("PhotoPath", "")

    def remove_photo(self, record_id) -> str:
        """Remove server photo metadata using the cached original RecordVersion."""
        payload, _ = self._client.request("DELETE", f"/records/{record_id}/photo", {"record_version": self._version_for(record_id)})
        self._invalidate_photo_cache(record_id)
        self._data_version = int(payload["data_version"])
        self.refresh()
        return ""

    def rollback_photo_change(self, record_id) -> None:
        """Leave committed server photo operations intact because shared changes cannot be locally rolled back."""
        return None

    def list_field_definitions(self) -> list[FieldDefinition]:
        """Return cached field definitions from the current server refresh."""
        return list(self._definitions)

    def create_field_definition(self, values: dict[str, object], created_by: str) -> FieldDefinition:
        """Create a custom field; the server derives actor identity from the bearer token."""
        payload, _ = self._client.request("POST", "/field-definitions", {"values": values, "expected_version": self._data_version})
        self._data_version = int(payload["data_version"])
        self.refresh()
        return self._definition(payload["field_definition"])

    def update_field_definition(self, definition: FieldDefinition, values: dict[str, object]) -> FieldDefinition:
        """Update a custom field definition through the server."""
        payload, _ = self._client.request("PUT", f"/field-definitions/{definition.field_id}", {"values": values, "expected_version": self._data_version})
        self._data_version = int(payload["data_version"])
        self.refresh()
        return self._definition(payload["field_definition"])

    def delete_field_definition(self, definition: FieldDefinition) -> bool:
        """Delete or soft-disable a server-side custom field definition."""
        payload, _ = self._client.request("DELETE", f"/field-definitions/{definition.field_id}")
        self._data_version = int(payload["data_version"])
        self.refresh()
        return bool(payload["soft_deleted"])

    def export_records(self, records, path: str | Path, sheet_name: str, progress_callback=None) -> Path:
        """Request an Excel export then save returned bytes at the user's selected destination."""
        destination = Path(path)
        if destination.suffix.casefold() != ".xlsx" or destination.exists():
            raise RepositoryError("Choose a new export filename ending in .xlsx.")
        payload, _ = self._client.request("POST", "/exports", {"filename": destination.name, "query": self._state.query})
        if not isinstance(payload, bytes):
            raise RepositoryError("The server returned an invalid export.")
        try:
            destination.write_bytes(payload)
        except OSError as error:
            raise RepositoryError("The exported workbook could not be saved to this location.") from error
        return destination

    def get_data_version(self) -> int:
        """Return the latest cached global server data version."""
        return self._data_version

    def health(self) -> bool:
        """Check server availability without changing cached version state."""
        self.poll_data_version()
        return True

    def poll_data_version(self) -> int:
        """Return the server global version without downloading records or advancing local cache state."""
        payload, _ = self._client.request("GET", "/health")
        return int(payload.get("data_version", self._data_version))

    def filtered_indexes(self):
        """Return cached filtered row IDs for existing table highlighting."""
        return set(self._state.filtered_frame.index)

    def visible_records(self):
        """Return locally paginated cached server results."""
        return self._state.visible_page()

    def sort_records(self, column: object) -> None:
        """Sort cached server results without mutating authoritative data."""
        self._state.sort_by_column(column)

    def set_page_size(self, choice: str) -> None:
        """Set local UI pagination for cached server results."""
        self._state.set_page_size(choice)

    def set_current_page(self, page: int) -> None:
        """Set a bounded cached page number."""
        self._state.current_page = min(max(page, 1), self._state.page_count())

    def page_details(self) -> tuple[int, int, int, int]:
        """Return current UI pagination details."""
        return self._state.current_page, self._state.page_count(), len(self._state.filtered_frame), self._state.effective_page_size()

    def _version_for(self, record_id) -> int:
        """Return loaded version, fetching current record first when necessary."""
        if record_id not in self._versions:
            self.get_record(record_id)
        return self._versions[record_id]

    def _load_records(self, payload: dict, query: str = "") -> None:
        """Build cached DataFrame and retain record ID/version mappings from API envelopes."""
        records = payload.get("records", [])
        prior_versions = dict(self._versions)
        self._versions.clear()
        rows, indexes = [], []
        for record in records:
            self._remember_record(record)
            indexes.append(record["record_id"])
            rows.append(record["values"])
        self._state.set_frame(pd.DataFrame(rows, index=indexes))
        self._state.search(query, lambda data, _query: data.copy())
        for record_id, old_version in prior_versions.items():
            if self._versions.get(record_id) != old_version:
                self._invalidate_photo_cache(record_id)

    def _remember_record(self, record: dict) -> None:
        """Retain only the optimistic version required for the next mutation."""
        self._versions[record["record_id"]] = int(record["record_version"])

    def _invalidate_photo_cache(self, record_id) -> None:
        """Remove every cached image for one changed or deleted record identifier."""
        normalized = str(record_id)
        for key in [item for item in self._photo_cache if item[0] == normalized]:
            self._photo_cache.pop(key, None)

    @staticmethod
    def _json_values(values: dict[object, object]) -> dict[str, Any]:
        """Convert DataFrame mappings to JSON values without NaN."""
        return {str(key): RemoteRepository._json_value(value) for key, value in values.items()}

    @staticmethod
    def _json_value(value: object):
        """Convert scalar pandas and NumPy values to JSON primitives."""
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
    def _definition(values: dict) -> FieldDefinition:
        """Build a domain definition from the API snake-case response."""
        return FieldDefinition(**values)
