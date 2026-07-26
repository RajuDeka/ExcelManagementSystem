"""Offline login dialog with remembered local username support."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QLineEdit, QPushButton, QVBoxLayout

from models.session import Session
from services.settings_service import SettingsService
from repositories.repository import RecordRepository, RepositoryError
from repositories.remote_repository import ServerUnavailableError
from ui.background_worker import run_in_background
from utils.dialogs import show_error


class LoginWindow(QDialog):
    """Authenticates a local user before the main window opens."""

    authenticated = Signal(Session)

    def __init__(self, repository: RecordRepository, settings_service: SettingsService, parent=None) -> None:
        """Create the login form using local account and settings services."""
        super().__init__(parent)
        self._repository = repository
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
        self._sign_in_button = QPushButton("Sign In")
        self._sign_in_button.clicked.connect(self._login)
        self._password.returnPressed.connect(self._login)
        form = QFormLayout()
        form.addRow("Username", self._username)
        form.addRow("Password", self._password)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addWidget(self._remember_username)
        layout.addWidget(self._sign_in_button)
        self._background_thread = None
        self._password.setFocus()

    def _login(self) -> None:
        """Validate local credentials and persist the username preference."""
        # Passwords are never stored in settings or returned from the service.
        if getattr(self._repository, "is_remote", False):
            self._sign_in_button.setEnabled(False)
            username, password = self._username.text(), self._password.text()
            self._background_thread = run_in_background(self, lambda: self._repository.authenticate(username, password),
                                                        self._complete_remote_login, self._remote_login_failed)
            return
        try:
            user = self._repository.authenticate(self._username.text(), self._password.text())
        except RepositoryError as error:
            show_error(self, str(error), "Sign In Unavailable")
            return
        if not user:
            show_error(self, "Username or password is incorrect.", "Sign In Failed")
            return
        self._settings["last_username"] = user.username if self._remember_username.isChecked() else ""
        self._settings_service.save(self._settings)
        self.authenticated.emit(Session(user))
        self.accept()

    def _complete_remote_login(self, user) -> None:
        """Persist the remembered username after a non-blocking successful server authentication."""
        self._sign_in_button.setEnabled(True)
        if not user:
            show_error(self, "Username or password is incorrect.", "Sign In Failed")
            return
        self._settings["last_username"] = user.username if self._remember_username.isChecked() else ""
        self._settings_service.save(self._settings)
        self.authenticated.emit(Session(user))
        self.accept()

    def _remote_login_failed(self, error: Exception) -> None:
        """Show a clear offline error without storing or retrying the entered password."""
        self._sign_in_button.setEnabled(True)
        message = "Server unavailable. Check that the server PC is on and connected to the LAN." if isinstance(error, ServerUnavailableError) else str(error)
        show_error(self, message, "Sign In Unavailable")
