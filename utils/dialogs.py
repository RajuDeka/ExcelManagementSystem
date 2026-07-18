"""Consistent, friendly application dialogs."""

from PySide6.QtWidgets import QMessageBox, QWidget


def show_error(parent: QWidget, message: str, title: str = "Excel Management System") -> None:
    """Show a non-technical error message to the user."""
    # Keep error presentation consistent across every window.
    QMessageBox.critical(parent, title, message)


def show_info(parent: QWidget, message: str, title: str = "Excel Management System") -> None:
    """Show an informational message to the user."""
    # Keep confirmations visually consistent.
    QMessageBox.information(parent, title, message)


def confirm(parent: QWidget, message: str, title: str = "Confirm") -> bool:
    """Ask a destructive-operation confirmation question."""
    # Default to No to protect user data.
    answer = QMessageBox.question(parent, title, message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    return answer == QMessageBox.Yes
