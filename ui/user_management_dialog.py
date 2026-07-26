"""Administrator dialog for local user lifecycle management."""

from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from models.user import UserRole
from repositories.repository import RecordRepository, RepositoryError
from utils.dialogs import confirm, show_error


class UserManagementDialog(QDialog):
    """Allows administrators to add and remove local user accounts."""

    def __init__(self, repository: RecordRepository, acting_username: str, parent=None) -> None:
        """Create user administration controls for the active admin."""
        super().__init__(parent)
        self._repository = repository
        self._acting_username = acting_username
        self.setWindowTitle("Manage Users")
        self.resize(560, 390)
        self._table = QTableWidget(0, 2)
        self._table.setHorizontalHeaderLabels(["Username", "Role"])
        self._username, self._password, self._role = QLineEdit(), QLineEdit(), QComboBox()
        self._password.setPlaceholderText("At least 8 characters")
        self._password.setEchoMode(QLineEdit.Password)
        self._role.addItems([role.value for role in UserRole])
        self._message = QLabel()
        self._message.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Username", self._username)
        form.addRow("Password (8+ characters)", self._password)
        form.addRow("Role", self._role)
        add_button, role_button, delete_button, close_button = QPushButton("Add User"), QPushButton("Update Role"), QPushButton("Delete Selected"), QPushButton("Close")
        add_button.clicked.connect(self._add_user)
        role_button.clicked.connect(self._update_role)
        delete_button.clicked.connect(self._delete_user)
        close_button.clicked.connect(self.accept)
        controls = QHBoxLayout()
        controls.addWidget(add_button)
        controls.addWidget(role_button)
        controls.addWidget(delete_button)
        controls.addStretch()
        controls.addWidget(close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self._table)
        layout.addLayout(form)
        layout.addWidget(self._message)
        layout.addLayout(controls)
        self._refresh()

    def _refresh(self) -> None:
        """Reload the account table from local storage."""
        # Rebuild the small account grid after each change.
        users = self._repository.list_users()
        self._table.setRowCount(len(users))
        for row, user in enumerate(users):
            self._table.setItem(row, 0, QTableWidgetItem(user.username))
            self._table.setItem(row, 1, QTableWidgetItem(user.role.value))
        self._table.resizeColumnsToContents()

    def _add_user(self) -> None:
        """Create a user from the form's validated input."""
        # Delegate password hashing and duplicate validation to AuthService.
        try:
            self._repository.add_user(self._username.text(), self._password.text(), UserRole(self._role.currentText()))
            self._username.clear()
            self._password.clear()
            self._refresh()
            self._set_message("User created successfully.", is_error=False)
        except RepositoryError as error:
            self._set_message(str(error), is_error=True)

    def _update_role(self) -> None:
        """Change the selected user's role to the selected role value."""
        # Last-admin safeguards remain in the testable authentication service.
        row = self._table.currentRow()
        if row < 0:
            show_error(self, "Select a user whose role you want to update.")
            return
        username = self._table.item(row, 0).text()
        try:
            self._repository.set_user_role(username, UserRole(self._role.currentText()), self._acting_username)
            self._refresh()
            self._set_message("User role updated successfully.", is_error=False)
        except RepositoryError as error:
            self._set_message(str(error), is_error=True)

    def _delete_user(self) -> None:
        """Delete the selected account after confirmation."""
        # Protect the active account and final admin in the service layer.
        row = self._table.currentRow()
        if row < 0:
            show_error(self, "Select a user to delete.")
            return
        username = self._table.item(row, 0).text()
        if confirm(self, f"Delete user '{username}'? This cannot be undone."):
            try:
                self._repository.delete_user(username, self._acting_username)
                self._refresh()
                self._set_message("User deleted successfully.", is_error=False)
            except RepositoryError as error:
                self._set_message(str(error), is_error=True)

    def _set_message(self, message: str, is_error: bool) -> None:
        """Show an in-dialog success or validation message without hiding it behind the dialog."""
        # Inline messages make password policy and file-write failures immediately visible.
        color = "#c62828" if is_error else "#1b5e20"
        self._message.setStyleSheet(f"color: {color}; font-weight: 600;")
        self._message.setText(message)
