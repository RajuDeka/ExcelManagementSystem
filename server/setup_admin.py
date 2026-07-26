"""Interactive, local-only provisioning of the first LAN-server administrator."""

import argparse
from getpass import getpass
from pathlib import Path
import sys

from models.user import UserRole
from server.config import ServerConfig
from services.auth_service import AuthService, AuthError


def _users_path(arguments: argparse.Namespace) -> Path:
    """Resolve an explicit users file or the configured server-owned users.json path."""
    if arguments.users_path:
        return Path(arguments.users_path).expanduser().resolve()
    config = ServerConfig.from_file(arguments.config)
    return config.data_root / "users.json"


def main() -> int:
    """Create the first administrator without placing credentials in source, config, or logs."""
    parser = argparse.ArgumentParser(description="Provision the first Excel Management System server administrator.")
    parser.add_argument("--config", default="server_config.json", help="Path to the server configuration file.")
    parser.add_argument("--users-path", help="Optional explicit users.json path for local development provisioning.")
    arguments = parser.parse_args()
    try:
        users_path = _users_path(arguments)
        service = AuthService(users_path)
        if service.list_users():
            sys.stdout.write("An administrator account already exists. Use the application to manage users.\n")
            return 1
        username = input("Administrator username: ").strip()
        password = getpass("Administrator password: ")
        confirm = getpass("Confirm password: ")
        if password != confirm:
            sys.stdout.write("Passwords do not match. No account was created.\n")
            return 1
        service.add_user(username, password, UserRole.ADMIN)
    except (AuthError, OSError, ValueError) as error:
        sys.stdout.write(f"Administrator setup failed: {error}\n")
        return 1
    sys.stdout.write("Administrator account created successfully.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
