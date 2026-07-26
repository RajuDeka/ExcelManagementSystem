"""Typed definition for an administrator-managed custom person field."""

from dataclasses import dataclass


DATA_TYPES = (
    "Single-line text", "Multiline text", "Integer", "Decimal", "Date", "Boolean", "Choice list",
)


@dataclass(frozen=True, slots=True)
class FieldDefinition:
    """Describes one stable custom field and its Excel-backed storage column."""

    field_id: str
    field_name: str
    display_label: str
    data_type: str
    section: str
    display_order: int
    required: bool
    active: bool
    editable_by_editor: bool
    created_at: str
    created_by: str
    choices: str = ""

    @property
    def storage_column(self) -> str:
        """Return the internal Records-sheet column that remains stable across label changes."""
        return f"Custom_{self.field_id}"


def active_definitions(definitions: list[FieldDefinition]) -> list[FieldDefinition]:
    """Return active definitions in the deterministic section and display order used by all clients."""
    return sorted((item for item in definitions if item.active), key=lambda item: (item.section.casefold(), item.display_order, item.field_id))


def choice_values(definition: FieldDefinition) -> list[str]:
    """Return the pipe-separated choice list configured for one definition."""
    return [item.strip() for item in definition.choices.split("|") if item.strip()]


def is_custom_storage_column(column: object) -> bool:
    """Return whether a Records column is an internal FieldId-backed custom value column."""
    return str(column).startswith("Custom_CF_")
