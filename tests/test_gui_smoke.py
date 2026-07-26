"""Optional PySide6 smoke tests for application composition and login behavior."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PYSIDE6_AVAILABLE = importlib.util.find_spec("PySide6") is not None
if PYSIDE6_AVAILABLE:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is required for GUI smoke tests.")
class GuiSmokeTests(unittest.TestCase):
    """Smoke-test the application startup composition and login authentication signal."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create one headless QApplication for the optional GUI test class."""
        cls.application = QApplication.instance() or QApplication([])

    def test_main_starts_and_exits_when_login_is_cancelled(self) -> None:
        """Construct the application startup path without displaying a real login window."""
        # Cancelled login is a safe startup smoke path and does not need live user input.
        import main as application_main

        class CancelledLogin:
            """Minimal login replacement that models a user closing the login dialog."""

            def __init__(self, *_args) -> None:
                """Create the replacement login dialog."""
                self.authenticated = type("Signal", (), {"connect": lambda *_args: None})()

            def exec(self) -> int:
                """Return a rejected dialog result."""
                return 0

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(application_main.ApplicationDataService, "prepare", return_value=Path(directory)), \
                    patch.object(application_main, "LoginWindow", CancelledLogin), \
                    patch.object(application_main, "QApplication", return_value=self.application):
                self.assertEqual(application_main.main(), 0)

    def test_login_window_authenticates_valid_local_credentials(self) -> None:
        """Verify the login UI emits an authenticated session for a valid account."""
        # The login form receives the repository rather than an authentication implementation.
        from models.user import UserRole
        from repositories.local_repository import LocalRepository
        from services.auth_service import AuthService
        from services.settings_service import SettingsService
        from ui.login_window import LoginWindow

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            auth = AuthService(root / "users.json")
            auth.add_user("smokeuser", "SmokePass1", UserRole.EDITOR)
            settings_service = SettingsService(root / "config.json")
            login = LoginWindow(LocalRepository(auth, settings_service.load(), root), settings_service)
            sessions = []
            login.authenticated.connect(sessions.append)
            login._username.setText("smokeuser")
            login._password.setText("SmokePass1")
            login._login()
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].user.username, "smokeuser")
