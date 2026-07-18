"""Offline login dialog with remembered local username support."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QLineEdit, QPushButton, QVBoxLayout

from models.session import Session
from services.auth_service import AuthError, AuthService
from services.settings_service import SettingsService
from utils.dialogs import show_error


class LoginWindow(QDialog):
    """Authenticates a local user before the main window opens."""

    authenticated = Signal(Session)

    def __init__(self, auth_service: AuthService, settings_service: SettingsService, parent=None) -> None:
        """Create the login form using local account and settings services."""
        super().__init__(parent)
        self._auth_service = auth_service
        self._settings_service = settings_service
        self._settings = settings_service.load()
        self.setWindowTitle("Excel Management System - Sign In")
        self.setFixedWidth(370)
        self._username = QLineEdit(self._settings.get("last_username", ""))
        self._username.setPlaceholderText("Username")
        self._password = QLineEdit()
        self._password.setPlaceholderText("Password")
        self._password.setEchoMode(QLineEdit.Password)
        self._remember_username = QCheckBox("Remember username")
        self._remember_username.setChecked(bool(self._username.text()))
        button = QPushButton("Sign In")
        button.clicked.connect(self._login)
        self._password.returnPressed.connect(self._login)
        form = QFormLayout()
        form.addRow("Username", self._username)
        form.addRow("Password", self._password)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addWidget(self._remember_username)
        layout.addWidget(button)
        self._password.setFocus()

    def _login(self) -> None:
        """Validate local credentials and persist the username preference."""
        # Passwords are never stored in settings or returned from the service.
        try:
            user = self._auth_service.authenticate(self._username.text(), self._password.text())
        except AuthError as error:
            show_error(self, str(error), "Sign In Unavailable")
            return
        if not user:
            show_error(self, "Username or password is incorrect.", "Sign In Failed")
            return
        self._settings["last_username"] = user.username if self._remember_username.isChecked() else ""
        self._settings_service.save(self._settings)
        self.authenticated.emit(Session(user))
        self.accept()
