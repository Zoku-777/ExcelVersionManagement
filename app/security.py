"""Password hashing and JWT helpers.

Only the standard library is used for hashing (``pbkdf2_hmac`` / SHA-256 with a
per-password random salt), which keeps the container free of native build
dependencies such as bcrypt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from . import config

_ALGORITHM = "HS256"
_ALGO_ID = "pbkdf2_sha256"
_ITERATIONS = 260_000
_SALT_BYTES = 16


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = os.urandom(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return "$".join(
        [
            _ALGO_ID,
            str(_ITERATIONS),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        ]
    )


def verify_password(password: str, stored: str) -> bool:
    if not stored:
        return False
    try:
        algo, iterations, salt_b64, digest_b64 = stored.split("$")
        if algo != _ALGO_ID:
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(iterations)
        )
        return hmac.compare_digest(candidate, expected)
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------
def password_fingerprint(password_hash: str) -> str:
    """Derive a token claim that changes whenever the password hash changes."""
    return hmac.new(
        config.SECRET_KEY.encode("utf-8"),
        password_hash.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_password_fingerprint(password_hash: str, fingerprint: object) -> bool:
    if not isinstance(fingerprint, str):
        return False
    return hmac.compare_digest(password_fingerprint(password_hash), fingerprint)


def create_access_token(
    subject: str | int,
    extra: dict[str, Any] | None = None,
    expires_minutes: int | None = None,
    *,
    password_hash: str | None = None,
) -> tuple[str, int]:
    """Return ``(token, expires_in_seconds)``."""
    minutes = expires_minutes or config.ACCESS_TOKEN_EXPIRE_MINUTES
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=minutes)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra:
        payload.update(extra)
    if password_hash is not None:
        payload["pwd"] = password_fingerprint(password_hash)
    token = jwt.encode(payload, config.SECRET_KEY, algorithm=_ALGORITHM)
    return token, int((expire - now).total_seconds())


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, config.SECRET_KEY, algorithms=[_ALGORITHM])
    except jwt.PyJWTError:
        return None
