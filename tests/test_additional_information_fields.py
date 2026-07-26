"""Tests for fixed record-level additional-information field migration and persistence."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from models.person_fields import ADDITIONAL_INFORMATION_FIELDS
from models.workbook_state import WorkbookState
from services.excel_service import ExcelService


class AdditionalInformationFieldTests(unittest.TestCase):
    """Verify older workbooks gain the fixed fields without losing existing information."""

    def test_old_workbook_migrates_edits_saves_and_reopens(self) -> None:
        """Append only missing fields, retain existing values/types, and persist long text through Excel."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.xlsx"
            original = pd.DataFrame({"Army Number": ["EX001"], "Name": ["Ada"], "Years": [7]})
            ExcelService().save(original, path)
            engine = ExcelService()
            state = WorkbookState()
            state.set_frame(engine.open_workbook(path))

            self.assertTrue(state.ensure_columns(ADDITIONAL_INFORMATION_FIELDS))
            self.assertEqual(state.frame.columns.tolist()[:3], ["Army Number", "Name", "Years"])
            self.assertEqual(state.frame.loc[0, "Years"], 7)
            self.assertEqual(state.frame.columns.tolist()[-7:], list(ADDITIONAL_INFORMATION_FIELDS))
            updated = state.frame.loc[0].to_dict()
            updated["Remarks"] = "Requires follow-up\nwith unit office."
            updated["Previous Awards"] = "Service Medal"
            updated["Courses"] = "Leadership"
            state.update_record(0, updated)
            engine.save(state.frame, path)

            reopened = ExcelService().open_workbook(path)
            self.assertEqual(reopened.loc[0, "Remarks"], "Requires follow-up\nwith unit office.")
            self.assertEqual(reopened.loc[0, "Previous Awards"], "Service Medal")
            self.assertEqual(reopened.loc[0, "Years"], 7)
            self.assertTrue(all(field in reopened.columns for field in ADDITIONAL_INFORMATION_FIELDS))
            self.assertEqual(ExcelService.search_all_columns(reopened, "follow-up").index.tolist(), [0])
            self.assertTrue(any(path.parent.joinpath("backups").glob("legacy_*.xlsx")))
            exported = Path(directory) / "additional-fields-export.xlsx"
            ExcelService().export(reopened, exported)
            self.assertEqual(ExcelService().open_workbook(exported).loc[0, "Courses"], "Leadership")
            copied = Path(directory) / "additional-fields-copy.xlsx"
            engine.save_as(reopened, copied)
            self.assertEqual(ExcelService().open_workbook(copied).loc[0, "General Notes"], "")

    def test_schema_migration_is_idempotent_and_undoable(self) -> None:
        """Avoid duplicate columns and retain one reversible migration snapshot."""
        state = WorkbookState()
        state.set_frame(pd.DataFrame({"ID": [1]}))
        self.assertTrue(state.ensure_columns(ADDITIONAL_INFORMATION_FIELDS))
        self.assertFalse(state.ensure_columns(ADDITIONAL_INFORMATION_FIELDS))
        self.assertTrue(state.undo())
        self.assertEqual(state.frame.columns.tolist(), ["ID"])


if __name__ == "__main__":
    unittest.main()
