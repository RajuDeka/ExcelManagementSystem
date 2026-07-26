"""Structured, local-only server logging utilities."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import hashlib


class JsonFormatter(logging.Formatter):
    """Render log records as one JSON object per line for offline support diagnostics."""

    def format(self, record: logging.LogRecord) -> str:
        """Convert standard LogRecord values to a compact JSON event."""
        return json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), "level": record.levelname,
                           "event": record.getMessage(), "logger": record.name}, ensure_ascii=False)


class JsonFileHandler(logging.Handler):
    """Append one structured log event at a time without retaining a Windows file lock."""

    def __init__(self, path: Path) -> None:
        """Store the destination whose parent has already been created."""
        super().__init__()
        self._path = path

    def emit(self, record: logging.LogRecord) -> None:
        """Open, append, and close each event so backups and test cleanup can proceed safely."""
        try:
            with self._path.open("a", encoding="utf-8") as file:
                file.write(self.format(record) + "\n")
        except OSError:
            self.handleError(record)


def configure_logging(log_path: Path) -> logging.Logger:
    """Configure an idempotent JSON-file logger inside the server-owned data directory."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"excel_management_server.{hashlib.sha256(str(log_path.resolve()).encode()).hexdigest()[:12]}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = JsonFileHandler(log_path)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    return logger


def close_logging(logger: logging.Logger) -> None:
    """Flush and close server log handles so Windows can release the data directory cleanly."""
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
