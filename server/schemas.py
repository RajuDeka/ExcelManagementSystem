"""Validated request and response bodies for the LAN server API."""

from typing import Any

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    """Credentials supplied to create a trusted-LAN session."""

    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class RecordRequest(BaseModel):
    """Arbitrary workbook-column values with an optional optimistic version guard."""

    values: dict[str, Any]
    expected_version: int | None = Field(default=None, ge=0)
    record_version: int | None = Field(default=None, ge=1)


class DeleteRecordRequest(BaseModel):
    """Optional behavior for deletion of a record with a managed profile photo."""

    remove_photo: bool = False
    expected_version: int | None = Field(default=None, ge=0)
    record_version: int = Field(ge=1)


class PhotoVersionRequest(BaseModel):
    """Record version required before replacing or removing a profile photo."""

    record_version: int = Field(ge=1)


class SearchRequest(BaseModel):
    """Case-insensitive partial match phrase for all record columns."""

    query: str = Field(default="", max_length=500)


class FieldDefinitionRequest(BaseModel):
    """Administrator-managed custom-field values passed to existing validation rules."""

    values: dict[str, Any]
    expected_version: int | None = Field(default=None, ge=0)


class ExportRequest(BaseModel):
    """Request an Excel-only server-side export with an optional search filter."""

    filename: str = Field(min_length=6, max_length=120)
    query: str = Field(default="", max_length=500)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        """Reject path characters before the store also validates server destination containment."""
        if any(character in value for character in ("/", "\\", "..")):
            raise ValueError("Filename must not contain a path.")
        return value


class ChangePasswordRequest(BaseModel):
    """Current and replacement credentials for the authenticated account."""

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class UserRequest(BaseModel):
    """Administrator request to create a role-assigned local account."""

    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8, max_length=256)
    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        """Accept only the three application roles before business processing begins."""
        if value not in {"Admin", "Editor", "Viewer"}:
            raise ValueError("Role must be Admin, Editor, or Viewer.")
        return value


class RoleRequest(BaseModel):
    """Administrator request to change one account role."""

    role: str

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        """Accept only the three application roles before business processing begins."""
        if value not in {"Admin", "Editor", "Viewer"}:
            raise ValueError("Role must be Admin, Editor, or Viewer.")
        return value
