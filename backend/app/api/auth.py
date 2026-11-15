from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import add_audit, audit_user
from ..config import get_settings
from ..db import get_db
from ..models import User
from ..security import (
    COOKIE_NAME,
    LOCK_MINUTES,
    MAX_FAILED_LOGINS,
    client_ip,
    create_session_token,
    get_current_user,
    hash_password,
    validate_new_password,
    verify_password,
)
from .serializers import user_out

router = APIRouter(prefix="/api/auth", tags=["auth"])

USERNAME_PATTERN = r"^[a-zA-Z0-9_.-]{3,64}$"


class SetupBody(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    full_name: str = Field(default="", max_length=128)
    password: str = Field(min_length=1, max_length=256)


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class PasswordBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=s.session_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=s.environment == "production",
        path="/",
    )


async def _user_count(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(User))).scalar_one()


@router.get("/setup-status")
async def setup_status(db: AsyncSession = Depends(get_db)):
    """True until the first administrator account exists."""
    return {"needs_setup": await _user_count(db) == 0}


@router.post("/setup", status_code=status.HTTP_201_CREATED)
async def setup(body: SetupBody, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Create the first administrator. Works only while there are no users."""
    if await _user_count(db) > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Setup is already complete. Sign in instead.")
    validate_new_password(body.password)
    user = User(username=body.username.lower(), full_name=body.full_name.strip(),
                password_hash=hash_password(body.password), role="admin")
    db.add(user)
    await db.flush()
    audit_user(db, user, "auth.setup", resource_type="user", resource_id=str(user.id), ip=client_ip(request))
    await db.commit()
    _set_cookie(response, create_session_token(user))
    return user_out(user)


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    username = body.username.strip().lower()
    user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    generic = HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password.")
    if user is None:
        hash_password(body.password)  # keep timing similar whether or not the user exists
        add_audit(db, action="auth.login_failed", actor=username[:64], detail={"reason": "unknown_user"},
                  ip=client_ip(request))
        await db.commit()
        raise generic
    locked_until = user.locked_until
    if locked_until is not None and locked_until.tzinfo is None:
        locked_until = locked_until.replace(tzinfo=timezone.utc)
    if locked_until and locked_until > now:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many failed attempts. Try again in {LOCK_MINUTES} minutes.")
    if not user.is_active or not verify_password(body.password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            user.failed_logins = 0
        audit_user(db, user, "auth.login_failed", ip=client_ip(request))
        await db.commit()
        raise generic
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    audit_user(db, user, "auth.login", ip=client_ip(request))
    await db.commit()
    _set_cookie(response, create_session_token(user))
    return user_out(user)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.post("/change-password")
async def change_password(body: PasswordBody, request: Request, response: Response,
                          user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The current password is wrong.")
    validate_new_password(body.new_password)
    user.password_hash = hash_password(body.new_password)
    db.add(user)
    audit_user(db, user, "auth.password_changed", ip=client_ip(request))
    await db.commit()
    # Every session issued with the old password is now invalid; this browser gets a fresh one.
    _set_cookie(response, create_session_token(user))
    return {"ok": True}
