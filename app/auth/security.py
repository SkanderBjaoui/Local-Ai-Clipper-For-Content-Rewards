"""Password hashing (argon2id) and credential validation."""
from __future__ import annotations

import re

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()
# Used to equalise timing when the account does not exist.
_DUMMY_HASH = _hasher.hash("clipforge-dummy-password")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    try:
        return _hasher.verify(hashed or _DUMMY_HASH, password) and hashed is not None
    except (VerificationError, InvalidHashError):
        return False


def validate_new_credentials(username: str | None, email: str | None, password: str, confirm: str | None = None) -> str | None:
    """Return an error message or None."""
    if username is not None and not USERNAME_RE.match(username):
        return "Username must be 3-32 characters: letters, digits, '.', '_' or '-'."
    if email is not None and not EMAIL_RE.match(email):
        return "Please enter a valid email address."
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if len(password) > 128:
        return "Password is too long."
    if confirm is not None and password != confirm:
        return "Passwords do not match."
    return None
