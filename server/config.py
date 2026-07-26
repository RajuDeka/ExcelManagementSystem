"""Configuration for the LAN server process."""

from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import secrets


class ServerConfigurationError(ValueError):
    """Raised when the LAN server configuration is unsafe or incomplete."""


@dataclass(frozen=True, slots=True)
class ServerConfig:
    """Defines the local workbook, listener, session, and logging settings for one server."""

    data_root: Path
    workbook_path: Path
    host: str = "localhost"
    port: int = 8765
    token_secret: str = ""
    token_ttl_minutes: int = 480

    @classmethod
    def from_file(cls, path: str | Path) -> "ServerConfig":
        """Load server settings from a JSON file relative to that file's directory."""
        config_path = Path(path)
        try:
            values = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ServerConfigurationError("The server configuration could not be read.") from error
        if not isinstance(values, dict):
            raise ServerConfigurationError("The server configuration must be a JSON object.")
        root = config_path.parent
        data_root = root / str(values.get("data_root", "server_data"))
        workbook_path = root / str(values.get("workbook", "sample.xlsx"))
        return cls(data_root=data_root, workbook_path=workbook_path, host=str(values.get("host", "localhost")),
                   port=int(values.get("port", 8765)), token_secret=str(values.get("token_secret", "")),
                   token_ttl_minutes=int(values.get("token_ttl_minutes", 480))).validated()

    @classmethod
    def from_environment(cls, project_root: str | Path) -> "ServerConfig":
        """Build configuration from LAN_SERVER_* variables for controlled Windows deployment."""
        root = Path(project_root)
        return cls(data_root=root / os.getenv("LAN_SERVER_DATA_ROOT", "server_data"),
                   workbook_path=root / os.getenv("LAN_SERVER_WORKBOOK", "sample.xlsx"),
                   host=os.getenv("LAN_SERVER_HOST", "localhost"),
                   port=int(os.getenv("LAN_SERVER_PORT", "8765")),
                   token_secret=os.getenv("LAN_SERVER_TOKEN_SECRET", ""),
                   token_ttl_minutes=int(os.getenv("LAN_SERVER_TOKEN_TTL_MINUTES", "480"))).validated()

    def validated(self) -> "ServerConfig":
        """Validate a safe loopback/private-LAN bind address and operational limits."""
        if self.host == "localhost":
            is_loopback = True
            is_private = False
        else:
            try:
                address = ipaddress.ip_address(self.host)
            except ValueError as error:
                raise ServerConfigurationError("Server host must be localhost, 0.0.0.0, or a private LAN IP address.") from error
            is_loopback = address.is_loopback
            is_private = address.is_private
        if not (is_loopback or is_private or self.host == "0.0.0.0"):
            raise ServerConfigurationError("Server host must be loopback or a private LAN address.")
        if not 1 <= self.port <= 65535:
            raise ServerConfigurationError("Server port must be between 1 and 65535.")
        if not 5 <= self.token_ttl_minutes <= 1440:
            raise ServerConfigurationError("Token lifetime must be between 5 and 1440 minutes.")
        if not is_loopback and (len(self.token_secret) < 32 or self.token_secret.startswith("REPLACE_")):
            raise ServerConfigurationError("A unique token_secret of at least 32 characters is required for LAN server bindings.")
        return self

    @property
    def effective_token_secret(self) -> str:
        """Return configured secret or a process-only random secret for trusted LAN sessions."""
        return self.token_secret or secrets.token_urlsafe(48)
