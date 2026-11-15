"""Local authentication: argon2 password hashes, a signed session cookie (httpOnly,
SameSite=Lax), role checks, an Origin check for state-changing requests, and a
redaction helper used before anything is written to logs or the audit trail."""
from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, WebSocket, status
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .db import get_db
from .models import User

COOKIE_NAME = "aihq_session"
ROLES = ("viewer", "operator", "admin")
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 5

_hasher = PasswordHasher()
_SECRET_KEY_RE = re.compile(r"(pass(word)?|secret|token|api[_-]?key|authorization|credential|cookie)", re.I)
_SECRET_VALUE_RE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,})")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def validate_new_password(password: str) -> None:
    if len(password) < 10:
        raise HTTPException(422, "Password must be at least 10 characters.")
    if len(password) > 256:
        raise HTTPException(422, "Password is too long.")
    if password.isalpha() or password.isdigit():
        raise HTTPException(
            422, "Password must mix letters with digits or symbols."
        )


def _password_version(user: User) -> str:
    """Changes whenever the password changes, so a password change ends every older session."""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def create_session_token(user: User) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "pv": _password_version(user),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.session_minutes)).timestamp()),
    }
    return jwt.encode(payload, s.secret_key.get_secret_value(), algorithm="HS256")


def _decode(token: str) -> dict | None:
    try:
        return jwt.decode(token, get_settings().secret_key.get_secret_value(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


async def _user_from_token(token: str | None, db: AsyncSession) -> User | None:
    if not token:
        return None
    payload = _decode(token)
    if not payload:
        return None
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError):
        return None
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    if not hmac.compare_digest(str(payload.get("pv", "")), _password_version(user)):
        return None  # issued before the latest password change
    return user


def _token_from_request(request: Request) -> str | None:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        return token
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    user = await _user_from_token(_token_from_request(request), db)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    return user


def require_role(minimum: str):
    """Dependency factory: viewer < operator < admin."""
    need = ROLES.index(minimum)

    async def dep(user: User = Depends(get_current_user)) -> User:
        if ROLES.index(user.role) < need:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This action needs the {minimum} role.")
        return user

    return dep


async def websocket_user(ws: WebSocket, db: AsyncSession) -> User | None:
    origin = (ws.headers.get("origin") or "").rstrip("/")
    if origin and origin not in get_settings().cors_origin_list:
        return None
    return await _user_from_token(ws.cookies.get(COOKIE_NAME), db)


def origin_allowed(request: Request) -> bool:
    """CSRF guard: a browser always sends Origin on cross-site unsafe requests."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return True  # non-browser client (tests, curl); cookie is SameSite=Lax anyway
    allowed = set(get_settings().cors_origin_list)
    allowed.add(str(request.base_url).rstrip("/"))
    return origin.rstrip("/") in allowed


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def redact(value: Any, _depth: int = 0) -> Any:
    """Recursively mask secrets so they never reach logs, the audit trail or the UI."""
    if _depth > 6:
        return "…"
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(k, str) and _SECRET_KEY_RE.search(k):
                out[k] = "***"
            else:
                out[k] = redact(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]
    if isinstance(value, str):
        return _SECRET_VALUE_RE.sub("***", value)
    return value
