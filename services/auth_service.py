"""Offline, JSON-backed account and role management."""

import json
import os
from contextlib import suppress
from pathlib import Path
from typing import Protocol

from models.user import User, UserRole


class AuthError(ValueError):
    """Base error for authentication operations with safe user-facing messages."""


class UserStoreError(AuthError):
    """Raised when users.json cannot be read or safely written."""


class PasswordHasher(Protocol):
    """Defines the password-hashing dependency used by AuthService."""

    def hash_password(self, password: str) -> str:
        """Return a secure encoded password hash."""

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Return whether a plain-text password matches its stored hash."""


class BcryptPasswordHasher:
    """bcrypt password hasher loaded only when authentication is used."""

    def hash_password(self, password: str) -> str:
        """Create a salted bcrypt hash for a password."""
        # Import lazily so service tests can use a fake hasher without bcrypt installed.
        try:
            import bcrypt
        except ModuleNotFoundError as error:
            raise AuthError("The bcrypt security dependency is unavailable. Reinstall application dependencies.") from error
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Verify a password with bcrypt without exposing implementation details."""
        # Invalid legacy hashes are treated as non-matching credentials.
        try:
            import bcrypt
        except ModuleNotFoundError as error:
            raise AuthError("The bcrypt security dependency is unavailable. Reinstall application dependencies.") from error
        try:
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
        except (ValueError, TypeError):
            return False


class AuthService:
    """Manages local bcrypt-protected user accounts in users.json."""

    def __init__(self, users_path: Path, hasher: PasswordHasher | None = None, bootstrap: bool = True) -> None:
        """Initialize the user repository and create a bootstrap account if empty."""
        self._path = users_path
        self._hasher = hasher or BcryptPasswordHasher()
        if bootstrap and not self._path.exists():
            self._write([])
        if bootstrap and not self.list_users():
            self.add_user("admin", "Admin@123", UserRole.ADMIN)

    def authenticate(self, username: str, password: str) -> User | None:
        """Return the matching user when the supplied password is valid."""
        # Hash verification avoids exposing whether the username or password failed.
        user = next((item for item in self.list_users() if item.username.casefold() == username.strip().casefold()), None)
        if user and self._hasher.verify_password(password, user.password_hash):
            return user
        return None

    def list_users(self) -> list[User]:
        """Return all valid locally stored users sorted by name."""
        # Never overwrite a malformed account file; it may contain recoverable data.
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("users"), list):
                raise UserStoreError("users.json has an invalid structure. Restore it from a backup.")
            users = [User.from_dict(item) for item in raw.get("users", [])]
            names = [user.username.casefold() for user in users]
            if len(names) != len(set(names)):
                raise UserStoreError("users.json contains duplicate usernames. Restore it from a backup.")
            return sorted(users, key=lambda item: item.username.casefold())
        except FileNotFoundError:
            raise UserStoreError("The local users.json file is missing.") from None
        except UserStoreError:
            raise
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise UserStoreError("users.json is invalid or cannot be read. Restore it from a backup.") from error

    def add_user(self, username: str, password: str, role: UserRole) -> None:
        """Create an account after validating its unique username and password."""
        # Keep account creation validation consistent across UI entry points.
        username = username.strip()
        if len(username) < 3:
            raise ValueError("Username must contain at least 3 characters.")
        self._validate_password(password)
        users = self.list_users()
        if any(item.username.casefold() == username.casefold() for item in users):
            raise ValueError("That username already exists.")
        password_hash = self._hasher.hash_password(password)
        users.append(User(username, password_hash, role))
        self._write(users)

    def change_password(self, username: str, current_password: str, new_password: str) -> None:
        """Replace a user's password after verifying the current password."""
        # Require existing credentials before allowing a password change.
        user = self.authenticate(username, current_password)
        if not user:
            raise ValueError("Current password is incorrect.")
        self._validate_password(new_password, "New password")
        users = self.list_users()
        replacement = User(user.username, self._hasher.hash_password(new_password), user.role)
        self._write([replacement if item.username == user.username else item for item in users])

    def set_role(self, username: str, new_role: UserRole, acting_username: str) -> None:
        """Change a user's role while keeping at least one administrator."""
        # The currently signed-in administrator may not remove their own admin access.
        users = self.list_users()
        target = next((item for item in users if item.username.casefold() == username.strip().casefold()), None)
        if not target:
            raise ValueError("User was not found.")
        if target.username.casefold() == acting_username.casefold() and new_role != UserRole.ADMIN:
            raise ValueError("You cannot remove your own administrator access.")
        if target.role == UserRole.ADMIN and new_role != UserRole.ADMIN and sum(item.role == UserRole.ADMIN for item in users) == 1:
            raise ValueError("At least one administrator account must remain.")
        replacement = User(target.username, target.password_hash, new_role)
        self._write([replacement if item.username == target.username else item for item in users])

    def delete_user(self, username: str, acting_username: str) -> None:
        """Delete an account while protecting the active administrator and last admin."""
        # Avoid locking the installation out of administration.
        if username.casefold() == acting_username.casefold():
            raise ValueError("You cannot delete the account currently signed in.")
        users = self.list_users()
        target = next((item for item in users if item.username.casefold() == username.casefold()), None)
        if not target:
            raise ValueError("User was not found.")
        if target.role == UserRole.ADMIN and sum(item.role == UserRole.ADMIN for item in users) == 1:
            raise ValueError("At least one administrator account must remain.")
        self._write([item for item in users if item.username != target.username])

    def _write(self, users: list[User]) -> None:
        """Atomically persist the complete user list to local JSON storage."""
        # A replacement avoids partially written credentials if the app is interrupted.
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(f"{self._path.suffix}.tmp")
        try:
            temporary.write_text(json.dumps({"users": [user.to_dict() for user in users]}, indent=2), encoding="utf-8")
            os.replace(temporary, self._path)
        except OSError as error:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
            raise UserStoreError("users.json could not be saved. Check folder permissions.") from error

    @staticmethod
    def _validate_password(password: str, label: str = "Password") -> None:
        """Enforce the minimum local account password policy."""
        # Eight characters is a baseline suitable for a local offline application.
        if len(password) < 8:
            raise ValueError(f"{label} must contain at least 8 characters.")
