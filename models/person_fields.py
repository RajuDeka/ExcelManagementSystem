"""Fixed record-level additional-information schema for personnel workbooks."""


ADDITIONAL_INFORMATION_SECTIONS = (
    ("Notes and Feedback", ("Remarks", "Feedback", "Observations", "General Notes")),
    ("Professional Record", ("Previous Awards", "Courses", "Special Achievements")),
)
ADDITIONAL_INFORMATION_FIELDS = tuple(
    field for _section, fields in ADDITIONAL_INFORMATION_SECTIONS for field in fields
)
PHOTO_PATH_COLUMN = "PhotoPath"
INTERNAL_RECORD_ID_COLUMN = "InternalRecordId"
RECORD_VERSION_COLUMN = "RecordVersion"
LAST_MODIFIED_AT_COLUMN = "LastModifiedAt"
LAST_MODIFIED_BY_COLUMN = "LastModifiedBy"
RECORD_METADATA_COLUMNS = (INTERNAL_RECORD_ID_COLUMN, RECORD_VERSION_COLUMN, LAST_MODIFIED_AT_COLUMN, LAST_MODIFIED_BY_COLUMN)
LONG_TEXT_FIELDS = frozenset(field.casefold() for field in ADDITIONAL_INFORMATION_FIELDS)


def is_additional_information_field(column: object) -> bool:
    """Return whether a column is one of the fixed long-text person information fields."""
    # Comparison is case-insensitive so legacy workbooks with differently cased headers remain usable.
    return " ".join(str(column).casefold().split()) in LONG_TEXT_FIELDS
