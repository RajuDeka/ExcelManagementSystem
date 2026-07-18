"""In-memory user session state."""

from dataclasses import dataclass

from models.user import User, UserRole


@dataclass(slots=True)
class Session:
    """Represents the authenticated user for the current process."""

    user: User

    @property
    def can_edit(self) -> bool:
        """Return whether the user may modify workbook data."""
        # Editors and administrators can change workbook rows.
        return self.user.role in (UserRole.ADMIN, UserRole.EDITOR)

    @property
    def can_manage_users(self) -> bool:
        """Return whether the user may manage local accounts."""
        # User administration is reserved for administrators.
        return self.user.role == UserRole.ADMIN
