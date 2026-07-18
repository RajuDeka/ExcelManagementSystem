"""Validation rules for generic Excel table records."""

from collections.abc import Mapping

import pandas as pd


class RecordValidator:
    """Validates user-entered records before they change an in-memory DataFrame."""

    @classmethod
    def validate(cls, frame: pd.DataFrame, values: Mapping[object, object], exclude_index=None) -> str | None:
        """Return a friendly validation error or None when a record is valid and unique."""
        # Generic workbooks may allow blank individual fields, but never a wholly blank record.
        if not frame.columns.tolist():
            return "The workbook has no column headers for a new record."
        missing = [str(column) for column in frame.columns if column not in values]
        if missing:
            return "The record is missing values for: " + ", ".join(missing)
        if not any(cls._normalise(values[column]) for column in frame.columns):
            return "Enter at least one value before saving the record."
        duplicate = cls.find_duplicate_index(frame, values, exclude_index)
        if duplicate is not None:
            return "An identical record already exists. Duplicate records are not allowed."
        return None

    @classmethod
    def find_duplicate_index(cls, frame: pd.DataFrame, values: Mapping[object, object], exclude_index=None):
        """Return the first matching row index, ignoring an edited source row when supplied."""
        # Compare normalized values so whitespace and casing cannot bypass duplicate prevention.
        candidate = tuple(cls._normalise(values[column]) for column in frame.columns)
        for index, row in frame.iterrows():
            if index == exclude_index:
                continue
            existing = tuple(cls._normalise(row[column]) for column in frame.columns)
            if existing == candidate:
                return index
        return None

    @staticmethod
    def _normalise(value: object) -> str:
        """Return a comparison-safe normalized representation of one cell value."""
        # Treat empty cells consistently while retaining meaningful text and number values.
        if value is None or pd.isna(value):
            return ""
        return str(value).strip().casefold()
