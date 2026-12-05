# app/api/users.py
# -*- coding: utf-8 -*-
"""
Admin User Management API (authenticated).
Login / bootstrap registration live exclusively in `app/api/admin_auth.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.models.user_model import User
from app.utils.auth import get_current_admin
from config import SessionLocal

router = APIRouter(prefix="/admin/users", tags=["admin-users"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("", response_model=dict)
def list_users(
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role,
                "is_active": bool(u.is_active),
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            }
            for u in users
        ]
    }
