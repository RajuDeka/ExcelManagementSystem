"""Unit tests for record CRUD validation rules."""

import unittest

import pandas as pd

from utils.record_validation import RecordValidator


class RecordValidatorTests(unittest.TestCase):
    """Verify generic record validation before in-memory CRUD changes."""

    def setUp(self) -> None:
        """Create a small representative workbook DataFrame."""
        self.frame = pd.DataFrame({"ID": ["EMP-001", "EMP-002"], "Name": ["Ada", "Grace"], "Team": ["Engineering", "Research"]})

    def test_rejects_a_completely_blank_record(self) -> None:
        """Require at least one entered field for a new record."""
        # A blank row has no useful business value and should not be created.
        error = RecordValidator.validate(self.frame, {"ID": "", "Name": "  ", "Team": ""})
        self.assertIn("at least one value", error)

    def test_rejects_case_and_whitespace_variant_duplicate(self) -> None:
        """Prevent exact duplicate rows even when text casing differs."""
        # Normalizing input prevents accidental duplicate records.
        error = RecordValidator.validate(self.frame, {"ID": " emp-001 ", "Name": "ADA", "Team": "engineering"})
        self.assertIn("identical record", error)

    def test_allows_editing_a_record_without_matching_itself(self) -> None:
        """Exclude the current row during duplicate validation for edits."""
        # An unchanged record is valid when the row being edited is excluded.
        error = RecordValidator.validate(self.frame, {"ID": "EMP-001", "Name": "Ada", "Team": "Engineering"}, exclude_index=0)
        self.assertIsNone(error)

    def test_requires_all_known_column_keys(self) -> None:
        """Reject records that do not carry every table field."""
        # The record dialog normally supplies each field; this guards service callers too.
        error = RecordValidator.validate(self.frame, {"ID": "EMP-003", "Name": "Lin"})
        self.assertIn("missing values", error)


if __name__ == "__main__":
    unittest.main()
