# -*- coding: utf-8 -*-
"""
Authentication & JWT for Solunex Core 1 Admin (Cookie-Based).
Uses `bcrypt` directly (Python 3.10–3.13 compatible, no passlib dependency)
and `PyJWT` v2+.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import HTTPException, Request, status

from config import JWT_ALGORITHM, JWT_SECRET


def _to_bcrypt_bytes(password: str) -> bytes:
    """Encode and cap at 72 UTF-8 bytes per bcrypt specification."""
    return (password or "").encode("utf-8")[:72]


def hash_password(password: str) -> str:
    """Hash a password using bcrypt (12 rounds)."""
    hashed = bcrypt.hashpw(_to_bcrypt_bytes(password), bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    if not plain_password or not hashed_password:
        return False
    try:
        return bcrypt.checkpw(
            _to_bcrypt_bytes(plain_password),
            hashed_password.encode("utf-8"),
        )
    except Exception:
        return False


def create_admin_token(username: str, expires_in_minutes: int = 240) -> str:
    """Create a signed JWT token for admin authentication."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "iat": now,
        "exp": now + timedelta(minutes=expires_in_minutes),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    """Decode and verify a JWT token."""
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please login again.",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        )


def get_current_admin(request: Request) -> str:
    """Retrieve currently authenticated admin username from cookie."""
    token = request.cookies.get("sol_admin")
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    payload = decode_token(token)
    username = payload.get("sub")
    if not username:
        raise HTTPException(status_code=401, detail="Invalid token")

    return str(username)
