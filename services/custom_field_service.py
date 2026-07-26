"""Workbook-backed custom-field definitions, validation, and schema helpers."""

from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from uuid import uuid4

import pandas as pd
from openpyxl import load_workbook

from models.field_definition import DATA_TYPES, FieldDefinition
from models.person_fields import ADDITIONAL_INFORMATION_FIELDS, PHOTO_PATH_COLUMN
from services.excel_service import ExcelServiceError


FIELD_DEFINITIONS_SHEET = "FieldDefinitions"
DEFINITION_COLUMNS = (
    "FieldId", "FieldName", "DisplayLabel", "DataType", "Section", "DisplayOrder", "Required", "Active",
    "EditableByEditor", "CreatedAt", "CreatedBy", "Choices",
)
_SAFE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,50}$")


class CustomFieldError(Exception):
    """Raised for invalid custom field definitions or entered values."""


class CustomFieldService:
    """Owns definition-sheet I/O and type-safe custom-field rules without GUI dependencies."""

    def load_definitions(self, workbook_path: str | Path) -> list[FieldDefinition]:
        """Read FieldDefinitions when present, returning an empty schema for older workbooks."""
        # Missing definitions are a supported migration state, not a workbook error.
        path = Path(workbook_path)
        try:
            workbook = load_workbook(path, read_only=True, data_only=False)
            try:
                if FIELD_DEFINITIONS_SHEET not in workbook.sheetnames:
                    return []
                sheet = workbook[FIELD_DEFINITIONS_SHEET]
                rows = list(sheet.iter_rows(values_only=True))
            finally:
                workbook.close()
        except (OSError, ValueError) as error:
            raise ExcelServiceError("Field definitions could not be read from this workbook.") from error
        if not rows:
            return []
        headers = ["" if value is None else str(value) for value in rows[0]]
        positions = {header: index for index, header in enumerate(headers)}
        if "FieldId" not in positions:
            return []
        definitions = []
        for row in rows[1:]:
            values = {
                column: row[positions[column]] if column in positions and positions[column] < len(row) else ""
                for column in DEFINITION_COLUMNS
            }
            if self._text(values["FieldId"]):
                definitions.append(self._from_values(values))
        return self.sort_definitions(definitions)

    def create_definition(self, definitions: list[FieldDefinition], values: dict[str, object], created_by: str) -> FieldDefinition:
        """Validate and create one new definition with an immutable generated FieldId."""
        # The internal ID, not the editable label/name, ties saved Records values to this definition.
        normalized = self._validate_definition_values(definitions, values)
        return FieldDefinition(
            field_id=f"CF_{uuid4().hex}", created_at=datetime.now().isoformat(timespec="seconds"), created_by=created_by,
            **normalized,
        )

    def update_definition(self, definitions: list[FieldDefinition], existing: FieldDefinition,
                          values: dict[str, object]) -> FieldDefinition:
        """Validate a definition edit while preserving FieldId, creation metadata, and stored values."""
        # Renaming or reordering never changes storage_column because it derives only from FieldId.
        others = [definition for definition in definitions if definition.field_id != existing.field_id]
        normalized = self._validate_definition_values(others, values)
        return FieldDefinition(field_id=existing.field_id, created_at=existing.created_at, created_by=existing.created_by, **normalized)

    def definitions_frame(self, definitions: list[FieldDefinition]) -> pd.DataFrame:
        """Return an Excel-ready FieldDefinitions table in its stable schema order."""
        # Explicit columns preserve an empty definition sheet and prevent pandas header inference changes.
        rows = [{
            "FieldId": definition.field_id, "FieldName": definition.field_name,
            "DisplayLabel": definition.display_label, "DataType": definition.data_type, "Section": definition.section,
            "DisplayOrder": definition.display_order, "Required": definition.required, "Active": definition.active,
            "EditableByEditor": definition.editable_by_editor, "CreatedAt": definition.created_at,
            "CreatedBy": definition.created_by, "Choices": definition.choices,
        } for definition in self.sort_definitions(definitions)]
        return pd.DataFrame(rows, columns=DEFINITION_COLUMNS)

    @staticmethod
    def sort_definitions(definitions: list[FieldDefinition]) -> list[FieldDefinition]:
        """Return deterministic UI order by section, display order, and immutable ID."""
        return sorted(definitions, key=lambda item: (item.section.casefold(), item.display_order, item.field_id))

    @staticmethod
    def active_definitions(definitions: list[FieldDefinition]) -> list[FieldDefinition]:
        """Return only active definitions in their configured display order."""
        return [definition for definition in CustomFieldService.sort_definitions(definitions) if definition.active]

    @staticmethod
    def storage_columns(definitions: list[FieldDefinition]) -> tuple[str, ...]:
        """Return all internal storage column names, including disabled fields with preserved values."""
        return tuple(definition.storage_column for definition in definitions)

    @staticmethod
    def has_values(frame: pd.DataFrame, definition: FieldDefinition) -> bool:
        """Return whether any Records row contains a meaningful value for one custom field."""
        if definition.storage_column not in frame.columns:
            return False
        return bool(frame[definition.storage_column].map(CustomFieldService._text).str.len().gt(0).any())

    @staticmethod
    def validate_value(definition: FieldDefinition, value: object) -> str | None:
        """Return a friendly validation error for one custom-field value, or None when valid."""
        # Values remain Excel-friendly strings while this method enforces each declared field type.
        text = CustomFieldService._text(value)
        if definition.required and not text:
            return f"{definition.display_label} is required."
        if not text:
            return None
        try:
            if definition.data_type == "Integer":
                int(text)
            elif definition.data_type == "Decimal":
                Decimal(text)
            elif definition.data_type == "Date":
                date.fromisoformat(text)
            elif definition.data_type == "Boolean" and text.casefold() not in {"true", "false"}:
                return f"{definition.display_label} must be True or False."
            elif definition.data_type == "Choice list" and text not in CustomFieldService.choice_values(definition):
                return f"Choose a valid value for {definition.display_label}."
        except (ValueError, InvalidOperation):
            return f"{definition.display_label} must be a valid {definition.data_type.lower()}."
        return None

    @staticmethod
    def choice_values(definition: FieldDefinition) -> list[str]:
        """Return the configured pipe-separated choices for one Choice list definition."""
        return [choice.strip() for choice in definition.choices.split("|") if choice.strip()]

    @staticmethod
    def is_custom_storage_column(column: object) -> bool:
        """Return whether a Records header is managed as a custom-field value column."""
        return str(column).startswith("Custom_CF_")

    def _validate_definition_values(self, definitions: list[FieldDefinition], values: dict[str, object]) -> dict[str, object]:
        """Normalize one editable definition form and reject collisions or unsafe Excel names."""
        field_name = self._text(values.get("FieldName"))
        display_label = self._text(values.get("DisplayLabel"))
        data_type = self._text(values.get("DataType"))
        section = self._text(values.get("Section")) or "Custom Information"
        choices = self._text(values.get("Choices"))
        if not _SAFE_NAME.fullmatch(field_name):
            raise CustomFieldError("Field name must start with a letter and use only letters, numbers, or underscores.")
        reserved = {name.casefold() for name in (*ADDITIONAL_INFORMATION_FIELDS, PHOTO_PATH_COLUMN, *DEFINITION_COLUMNS)}
        if field_name.casefold() in reserved or field_name.casefold().startswith("custom_"):
            raise CustomFieldError("That field name is reserved for system-managed Excel data.")
        if not display_label:
            raise CustomFieldError("Enter a display label.")
        if data_type not in DATA_TYPES:
            raise CustomFieldError("Select a supported data type.")
        if any(definition.field_name.casefold() == field_name.casefold() for definition in definitions):
            raise CustomFieldError("A custom field with this field name already exists.")
        if data_type == "Choice list" and not self.choice_values(FieldDefinition("", "", "", "", "", 0, False, True, True, "", "", choices)):
            raise CustomFieldError("Enter one or more choices separated with |.")
        try:
            display_order = max(int(values.get("DisplayOrder", 0)), 0)
        except (TypeError, ValueError) as error:
            raise CustomFieldError("Display order must be a whole number.") from error
        return {
            "field_name": field_name, "display_label": display_label, "data_type": data_type, "section": section,
            "display_order": display_order, "required": self._bool(values.get("Required")),
            "active": self._bool(values.get("Active"), True), "editable_by_editor": self._bool(values.get("EditableByEditor"), True),
            "choices": choices,
        }

    @staticmethod
    def _from_values(values: dict[str, object]) -> FieldDefinition:
        """Convert one worksheet row to a defensive typed definition, skipping malformed optional values."""
        try:
            display_order = int(values["DisplayOrder"] or 0)
        except (TypeError, ValueError):
            display_order = 0
        return FieldDefinition(
            field_id=CustomFieldService._text(values["FieldId"]), field_name=CustomFieldService._text(values["FieldName"]),
            display_label=CustomFieldService._text(values["DisplayLabel"]), data_type=CustomFieldService._text(values["DataType"]),
            section=CustomFieldService._text(values["Section"]) or "Custom Information",
            display_order=display_order, required=CustomFieldService._bool(values["Required"]),
            active=CustomFieldService._bool(values["Active"], True), editable_by_editor=CustomFieldService._bool(values["EditableByEditor"], True),
            created_at=CustomFieldService._text(values["CreatedAt"]), created_by=CustomFieldService._text(values["CreatedBy"]),
            choices=CustomFieldService._text(values["Choices"]),
        )

    @staticmethod
    def _bool(value: object, default: bool = False) -> bool:
        """Convert common Excel/JSON boolean representations without treating blanks as true."""
        if value is None or (not isinstance(value, (list, tuple, dict)) and pd.isna(value)):
            return default
        return value if isinstance(value, bool) else str(value).strip().casefold() in {"true", "1", "yes", "y"}

    @staticmethod
    def _text(value: object) -> str:
        """Convert scalar Excel values into stripped strings while treating blanks as empty."""
        return "" if value is None or (not isinstance(value, (list, tuple, dict)) and pd.isna(value)) else str(value).strip()
