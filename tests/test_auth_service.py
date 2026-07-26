"""Unit tests for testable local account management rules."""

import json
import tempfile
import unittest
from pathlib import Path

from models.user import UserRole
from services.auth_service import AuthService, UserStoreError


class FakePasswordHasher:
    """Deterministic hasher used to test service rules without bcrypt runtime state."""

    def hash_password(self, password: str) -> str:
        """Return a deterministic test-only encoded password."""
        return f"test-hash::{password}"

    def verify_password(self, password: str, password_hash: str) -> bool:
        """Return whether a test password matches its deterministic hash."""
        return password_hash == self.hash_password(password)


class AuthServiceTests(unittest.TestCase):
    """Verify authentication, roles, and JSON account file safeguards."""

    def setUp(self) -> None:
        """Create an isolated users.json repository for each test."""
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.users_path = Path(self._temporary_directory.name) / "users.json"
        self.service = AuthService(self.users_path, FakePasswordHasher())
        self.service.add_user("testadmin", "TestAdminPass1", UserRole.ADMIN)

    def tearDown(self) -> None:
        """Remove the isolated test repository."""
        self._temporary_directory.cleanup()

    def test_explicit_admin_is_hashed_and_can_authenticate(self) -> None:
        """Hash an explicitly provisioned administrator without any built-in credential."""
        stored = json.loads(self.users_path.read_text(encoding="utf-8"))["users"][0]
        self.assertEqual(stored["role"], UserRole.ADMIN.value)
        self.assertNotEqual(stored["password_hash"], "TestAdminPass1")
        self.assertEqual(self.service.authenticate("TESTADMIN", "TestAdminPass1").username, "testadmin")

    def test_add_change_and_authenticate_user(self) -> None:
        """Create an editor, replace its password, and verify credentials."""
        # Password changes revoke the old credential immediately.
        self.service.add_user("editor", "StrongPass1", UserRole.EDITOR)
        self.assertEqual(self.service.authenticate("editor", "StrongPass1").role, UserRole.EDITOR)
        self.service.change_password("editor", "StrongPass1", "ChangedPass2")
        self.assertIsNone(self.service.authenticate("editor", "StrongPass1"))
        self.assertIsNotNone(self.service.authenticate("editor", "ChangedPass2"))

    def test_role_and_delete_protect_last_admin(self) -> None:
        """Prevent the only administrator from being demoted or removed."""
        # An installation must never become impossible to administer.
        with self.assertRaisesRegex(ValueError, "administrator"):
            self.service.set_role("testadmin", UserRole.VIEWER, "other-admin")
        self.service.add_user("secondadmin", "StrongPass1", UserRole.ADMIN)
        self.service.set_role("testadmin", UserRole.VIEWER, "secondadmin")
        self.assertEqual(self.service.authenticate("testadmin", "TestAdminPass1").role, UserRole.VIEWER)
        with self.assertRaisesRegex(ValueError, "administrator"):
            self.service.delete_user("secondadmin", "testadmin")

    def test_cannot_delete_active_user_or_duplicate_name(self) -> None:
        """Protect active user deletion and case-insensitive unique usernames."""
        # A signed-in account cannot delete itself through administrative tools.
        with self.assertRaisesRegex(ValueError, "currently signed in"):
            self.service.delete_user("testadmin", "testadmin")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.service.add_user("TESTADMIN", "StrongPass1", UserRole.VIEWER)

    def test_invalid_json_is_not_silently_replaced(self) -> None:
        """Raise a recovery-friendly error for a corrupted account store."""
        # A corrupt users file must not be overwritten with a blank account set.
        self.users_path.write_text("not JSON", encoding="utf-8")
        with self.assertRaises(UserStoreError):
            self.service.list_users()

    def test_duplicate_usernames_in_json_are_rejected(self) -> None:
        """Reject a manually corrupted store containing case-insensitive duplicate users."""
        # Authentication must never depend on ambiguous account ordering.
        self.users_path.write_text(json.dumps({"users": [
            {"username": "admin", "password_hash": "test-hash::Admin@123", "role": "Admin"},
            {"username": "ADMIN", "password_hash": "test-hash::OtherPass1", "role": "Viewer"},
        ]}), encoding="utf-8")
        with self.assertRaisesRegex(UserStoreError, "duplicate usernames"):
            self.service.list_users()


if __name__ == "__main__":
    unittest.main()
