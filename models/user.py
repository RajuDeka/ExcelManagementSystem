"""User account domain types."""

from dataclasses import dataclass
from enum import StrEnum


class UserRole(StrEnum):
    """Roles that define allowed operations in the application."""

    ADMIN = "Admin"
    EDITOR = "Editor"
    VIEWER = "Viewer"


@dataclass(frozen=True, slots=True)
class User:
    """A locally authenticated application user."""

    username: str
    password_hash: str
    role: UserRole

    def to_dict(self) -> dict[str, str]:
        """Return a JSON-serializable account representation."""
        # Keep the persisted JSON schema in one place.
        return {"username": self.username, "password_hash": self.password_hash, "role": self.role.value}

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> "User":
        """Build a user from its persisted JSON representation."""
        # Validate the role during deserialization.
        return cls(data["username"], data["password_hash"], UserRole(data["role"]))
