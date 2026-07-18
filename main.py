"""Application entry point for the offline Excel Management System."""

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from services.application_data_service import ApplicationDataService
from services.auth_service import AuthError, AuthService
from services.settings_service import SettingsService
from ui.login_window import LoginWindow
from ui.main_window import MainWindow


def main() -> int:
    """Create application services, authenticate, and show the main window."""
    # Keep mutable accounts/preferences stable when users switch between source and EXE runs.
    legacy_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    root = ApplicationDataService().prepare(legacy_root)
    application = QApplication(sys.argv)
    application.setApplicationName("Excel Management System")
    try:
        auth_service = AuthService(root / "users.json")
    except AuthError as error:
        QMessageBox.critical(None, "Excel Management System", str(error))
        return 1
    settings_service = SettingsService(root / "config.json")
    session_holder = []
    login = LoginWindow(auth_service, settings_service)
    login.authenticated.connect(session_holder.append)
    if not login.exec():
        return 0
    # A successful login emits exactly one authenticated session before the dialog closes.
    if not session_holder:
        return 0
    window = MainWindow(session_holder[0], auth_service, settings_service)
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
