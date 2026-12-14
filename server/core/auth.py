"""Authentication, scrypt password hashing, and HttpOnly session cookie helpers."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from typing import Any

from fastapi import Response

from server.core.db import PlatformDB
from server.core.models import ActionError

SESSION_COOKIE_NAME = "bg_session"
SESSION_TTL_SECONDS = 30 * 86400

AVATAR_PALETTE: tuple[str, ...] = (
    "#d7a64d",
    "#e63946",
    "#457b9d",
    "#2a9d8f",
    "#e76f51",
    "#8ab17d",
    "#9b5de5",
    "#f4a261",
)

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,20}$")
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Hash a plaintext password with a random 16-byte salt using scrypt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt$<salt>$<hash> string."""
    if not isinstance(stored_hash, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    if not salt or not expected:
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def hash_session_token(raw_token: str) -> str:
    """Hash a raw session cookie token with SHA-256 before DB lookup or storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def public_user_dict(user_row: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a user record with password_hash strictly omitted."""
    return {key: value for key, value in user_row.items() if key != "password_hash"}


def set_session_cookie(response: Response, raw_token: str) -> None:
    """Attach the persistent HttpOnly session cookie to a FastAPI response."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Clear the session cookie from a FastAPI response."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        path="/",
    )


def _pick_avatar_color(username: str) -> str:
    digest = hashlib.sha256(username.lower().encode("utf-8")).digest()
    return AVATAR_PALETTE[digest[0] % len(AVATAR_PALETTE)]


class AuthService:
    """Account registration, login, logout, and session-token verification."""

    def __init__(self, db: PlatformDB) -> None:
        self._db = db

    def _issue_session(self, user_id: int) -> str:
        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(raw_token)
        expires_at = time.time() + SESSION_TTL_SECONDS
        self._db.create_session(token_hash, user_id, expires_at)
        return raw_token

    def register(
        self,
        username: str,
        password: str,
        display_name: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        """Validate credentials, create a user account, and open a 30-day session."""
        clean_username = username.strip() if isinstance(username, str) else ""
        if not _USERNAME_RE.match(clean_username):
            raise ActionError(
                "INVALID_USERNAME",
                "El usuario debe tener entre 3 y 20 caracteres (letras, números, '-' o '_').",
            )
        if not isinstance(password, str) or not (6 <= len(password) <= 128):
            raise ActionError(
                "INVALID_PASSWORD",
                "La contraseña debe tener entre 6 y 128 caracteres.",
            )

        clean_display = display_name.strip() if isinstance(display_name, str) else ""
        final_display = clean_display[:24] if clean_display else clean_username
        avatar_color = _pick_avatar_color(clean_username)
        password_hash = hash_password(password)

        user_row = self._db.create_user(
            username=clean_username,
            display_name=final_display,
            password_hash=password_hash,
            avatar_color=avatar_color,
        )
        raw_token = self._issue_session(user_row["id"])
        return public_user_dict(user_row), raw_token

    def login(self, username: str, password: str) -> tuple[dict[str, Any], str]:
        """Verify user credentials case-insensitively and issue a new session."""
        clean_username = username.strip() if isinstance(username, str) else ""
        if not clean_username or not isinstance(password, str) or not password:
            raise ActionError("INVALID_CREDENTIALS", "Usuario o contraseña incorrectos.")

        user_row = self._db.get_user_by_username(clean_username)
        if user_row is None or not verify_password(password, user_row["password_hash"]):
            raise ActionError("INVALID_CREDENTIALS", "Usuario o contraseña incorrectos.")

        raw_token = self._issue_session(user_row["id"])
        return public_user_dict(user_row), raw_token

    def logout(self, raw_token: str | None) -> None:
        """Revoke the session associated with raw_token if provided."""
        if not raw_token or not isinstance(raw_token, str):
            return
        self._db.delete_session(hash_session_token(raw_token))

    def authenticate_token(self, raw_token: str | None) -> dict[str, Any] | None:
        """Return the sanitized user for a valid non-expired session token, or None."""
        if not raw_token or not isinstance(raw_token, str):
            return None
        user_row = self._db.get_session_user(hash_session_token(raw_token), time.time())
        if user_row is None:
            return None
        return public_user_dict(user_row)
