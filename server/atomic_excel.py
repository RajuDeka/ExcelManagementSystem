"""Atomic Excel persistence used exclusively by the LAN server."""

from contextlib import suppress
import os
from pathlib import Path
from uuid import uuid4

from services.excel_service import ExcelService, ExcelServiceError


class AtomicExcelService(ExcelService):
    """Save through a same-volume temporary workbook before replacing the authoritative workbook."""

    def save(self, frame, path=None, sheet_name=None, field_definitions=None):
        """Back up the current workbook, write a temp file, then atomically replace it where supported."""
        if path is None:
            return super().save(frame, path, sheet_name, field_definitions)
        destination = Path(path)
        temporary = destination.with_name(f".{destination.stem}.{uuid4().hex}.tmp{destination.suffix}")
        try:
            if destination.exists():
                self.create_backup(destination)
            saved = super().save(frame, temporary, sheet_name, field_definitions)
            os.replace(saved, destination)
            self.open_workbook(destination, sheet_name or 0)
            return destination
        except OSError as error:
            raise ExcelServiceError("The workbook could not be atomically replaced. Its previous version was kept.") from error
        finally:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
