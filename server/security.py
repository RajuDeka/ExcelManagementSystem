"""Small signed-token implementation for offline trusted-LAN sessions."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
import threading

from models.user import User, UserRole


class TokenError(ValueError):
    """Raised for missing, expired, malformed, or invalid server access tokens."""


class TokenService:
    """Issue and verify HMAC-signed, time-limited bearer tokens without an internet dependency."""

    def __init__(self, secret: str, ttl_minutes: int) -> None:
        """Configure the cryptographic secret and bounded session lifetime."""
        self._secret = secret.encode("utf-8")
        self._ttl = timedelta(minutes=ttl_minutes)
        self._revoked_tokens: set[bytes] = set()
        self._lock = threading.Lock()

    def issue(self, user: User) -> str:
        """Return a signed bearer token containing only username, role, expiry, and nonce."""
        payload = {"username": user.username, "role": user.role.value,
                   "expires_at": int((datetime.now(timezone.utc) + self._ttl).timestamp()),
                   "nonce": secrets.token_urlsafe(12)}
        encoded = self._encode(payload)
        signature = hmac.new(self._secret, encoded, hashlib.sha256).digest()
        return f"{self._base64(encoded)}.{self._base64(signature)}"

    def verify(self, token: str) -> tuple[str, UserRole]:
        """Verify a token and return the authenticated username and current claimed role."""
        try:
            with self._lock:
                if self._token_digest(token) in self._revoked_tokens:
                    raise TokenError("This session has been signed out.")
            encoded_text, signature_text = token.split(".", 1)
            encoded, signature = self._unbase64(encoded_text), self._unbase64(signature_text)
            expected = hmac.new(self._secret, encoded, hashlib.sha256).digest()
            if not hmac.compare_digest(signature, expected):
                raise TokenError("Invalid session token.")
            payload = json.loads(encoded.decode("utf-8"))
            if int(payload["expires_at"]) < int(datetime.now(timezone.utc).timestamp()):
                raise TokenError("Session token has expired.")
            return str(payload["username"]), UserRole(str(payload["role"]))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            if isinstance(error, TokenError):
                raise
            raise TokenError("Invalid session token.") from error

    def revoke(self, token: str) -> None:
        """Invalidate one issued token in this server process without retaining the token itself."""
        with self._lock:
            self._revoked_tokens.add(self._token_digest(token))

    @staticmethod
    def _token_digest(token: str) -> bytes:
        """Return a one-way identifier suitable for a short-lived in-memory revocation set."""
        return hashlib.sha256(token.encode("utf-8")).digest()

    @staticmethod
    def _encode(payload: dict) -> bytes:
        """Serialize token claims deterministically before signing."""
        return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")

    @staticmethod
    def _base64(value: bytes) -> str:
        """Produce URL-safe unpadded base64 text."""
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    @staticmethod
    def _unbase64(value: str) -> bytes:
        """Decode URL-safe base64 text after restoring padding."""
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
