"""Real email+password auth for ContractLens (CampusPilot pattern).

Passwords: PBKDF2-HMAC-SHA256, per-user salt, never stored in plaintext.
Sessions: opaque random token returned once; only its SHA256 hash is stored.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core import storage

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ITERATIONS = 240_000
SESSION_DAYS = 30
_failures: dict[str, list[float]] = {}


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iters, salt_hex, digest_hex = stored.split("$", 3)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt_hex), int(iters)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {"id": user["id"], "email": user["email"]}


def _make_session(user: dict[str, Any], db_path: Path | str | None = None) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    storage.create_session(
        {
            "id": f"ses_{uuid.uuid4().hex[:16]}",
            "user_id": user["id"],
            "token_hash": _token_hash(token),
            "expires_at": (_now() + timedelta(days=SESSION_DAYS)).isoformat(),
            "created_at": _now().isoformat(),
        },
        db_path=db_path,
    )
    return {"token": token, "user": _public_user(user)}


def signup(
    email: str,
    password: str,
    guest_id: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AuthError("Enter a valid email address.")
    if len(password or "") < 8:
        raise AuthError("Password must be at least 8 characters.")
    if storage.get_user_by_email(email, db_path=db_path):
        raise AuthError("An account with this email already exists. Sign in instead.", 409)
    user = {
        "id": f"usr_{uuid.uuid4().hex[:16]}",
        "email": email,
        "password_hash": _hash_password(password),
        "created_at": _now().isoformat(),
    }
    try:
        storage.create_user(user, db_path=db_path)
    except Exception as exc:
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower() or "23505" in str(exc):
            raise AuthError("An account with this email already exists. Sign in instead.", 409)
        raise
    if guest_id:
        storage.merge_guest_workspace(guest_id, user["id"], db_path=db_path)
    return _make_session(user, db_path=db_path)


def login(
    email: str,
    password: str,
    client_ip: str = "",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    email = (email or "").strip().lower()
    key = f"{client_ip}|{email}"
    now = time.time()
    recent = [t for t in _failures.get(key, []) if now - t < 600]
    _failures[key] = recent
    if len(recent) >= 10:
        raise AuthError("Too many attempts. Try again in a few minutes.", 429)
    user = storage.get_user_by_email(email, db_path=db_path)
    if not user or not _verify_password(password or "", user["password_hash"]):
        recent.append(now)
        _failures[key] = recent
        raise AuthError("Email or password is incorrect.", 401)
    _failures.pop(key, None)
    return _make_session(user, db_path=db_path)


def user_for_token(token: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    if not token:
        return None
    session = storage.get_session_by_token_hash(_token_hash(token), db_path=db_path)
    if not session:
        return None
    try:
        expires = datetime.fromisoformat(session["expires_at"])
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
    except Exception:
        return None
    if expires < _now():
        storage.delete_session_by_token_hash(_token_hash(token), db_path=db_path)
        return None
    user = storage.get_user_by_id(session["user_id"], db_path=db_path)
    return _public_user(user) if user else None


def logout(token: str, db_path: Path | str | None = None) -> None:
    if token:
        storage.delete_session_by_token_hash(_token_hash(token), db_path=db_path)
