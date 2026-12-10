"""Password hashing (Argon2id), session tokens, and CSRF protection."""

from __future__ import annotations

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# Explicit Argon2id password hasher with automatic per-password random salt.
_password_hasher = PasswordHasher(type=Type.ID)


def hash_password(password: str) -> str:
    """Hash a plaintext password using salted Argon2id."""
    return _password_hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    """Verify a submitted password against a stored Argon2id hash."""
    if not stored_hash or not password:
        return False
    try:
        return _password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False


def password_needs_rehash(stored_hash: str) -> bool:
    """Check whether a stored Argon2id hash should be upgraded."""
    try:
        return _password_hasher.check_needs_rehash(stored_hash)
    except Exception:
        return False


def generate_session_token() -> str:
    """Generate a cryptographically secure random session cookie token."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """Hash a session token with SHA-256 for server-side database storage."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    """Generate a cryptographically secure CSRF token."""
    return secrets.token_urlsafe(32)


def verify_csrf_token(expected: str | None, submitted: str | None) -> bool:
    """Constant-time verification of CSRF tokens."""
    if not expected or not submitted:
        return False
    return hmac.compare_digest(expected, submitted)
