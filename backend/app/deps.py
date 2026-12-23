"""Shared FastAPI dependencies for authentication and token helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import ApiToken, User


def hash_password(password: str) -> str:
    """Hash password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    if "$" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split("$", 1)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(digest.hex(), expected_hex)


def hash_token(raw_token: str) -> str:
    """Hash an opaque Bearer token with SHA-256 for DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_api_token(db: Session, user: User, label: str = "default") -> str:
    """Create and persist a new opaque Bearer token for a user."""
    raw_token = secrets.token_urlsafe(32)
    db.add(
        ApiToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            label=label,
            is_active=True,
        )
    )
    db.commit()
    return raw_token


def _resolve_user_from_header(authorization: Optional[str], db: Session) -> Optional[User]:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    raw_token = parts[1].strip()
    if not raw_token:
        return None

    token_row = db.scalar(
        select(ApiToken).where(
            ApiToken.token_hash == hash_token(raw_token),
            ApiToken.is_active.is_(True),
        )
    )
    if token_row is None:
        return None
    if token_row.expires_at is not None:
        exp = token_row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > exp:
            return None
    return db.get(User, token_row.user_id)


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    """Require a valid Bearer token and return the associated User."""
    user = _resolve_user_from_header(authorization, db)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid or missing Bearer token."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Return the authenticated User if a valid Bearer token is provided, else None."""
    return _resolve_user_from_header(authorization, db)
