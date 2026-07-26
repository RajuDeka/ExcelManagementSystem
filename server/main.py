"""Command-line entry point for running the LAN server on its designated Windows PC."""

from pathlib import Path
import sys

import uvicorn

from server.app import create_app
from server.config import ServerConfig


def main() -> None:
    """Load LAN settings and run the server without changing the desktop application's launch path."""
    project_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    config_path = project_root / "server_config.json"
    config = ServerConfig.from_file(config_path) if config_path.exists() else ServerConfig.from_environment(project_root)
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_config=None)


if __name__ == "__main__":
    main()
