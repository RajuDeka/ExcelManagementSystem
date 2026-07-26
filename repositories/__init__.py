"""Repository adapters for local and LAN-backed data access."""

from repositories.local_repository import LocalRepository
from repositories.remote_repository import RemoteRepository

__all__ = ["LocalRepository", "RemoteRepository"]
