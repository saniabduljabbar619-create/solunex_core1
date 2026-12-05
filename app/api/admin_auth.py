# app/api/admin_auth.py
# -*- coding: utf-8 -*-
"""
Unified Admin Authentication & First-Run Bootstrap Registration.
Single source of truth for `/admin/register`, `/admin/login`, and `/admin/logout`
using the `sol_admin` HTTPOnly JWT cookie.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.models.user_model import User
from app.utils.auth import create_admin_token, hash_password, verify_password
from config import ADMIN_PASSWORD, ADMIN_USERNAME, COOKIE_SECURE, SessionLocal

router = APIRouter(prefix="/admin", tags=["admin-auth"])
templates = Jinja2Templates(directory="app/templates")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db)):
    if db.query(User).first():
        return RedirectResponse(url="/admin/login", status_code=303)
    return templates.TemplateResponse(request=request, name="register.html", context={"error": None})


@router.post("/register", response_class=HTMLResponse)
def register_admin(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    """First-run bootstrap only: locked once the first admin exists."""
    if db.query(User).first():
        raise HTTPException(
            status_code=403,
            detail="Initial admin already exists. Registration is closed.",
        )

    username_clean = username.strip()
    email_clean = email.strip().lower()
    if len(password) < 8:
        return templates.TemplateResponse(
            request=request,
            name="register.html",
            context={"error": "Password must be at least 8 characters."},
            status_code=400,
        )

    user = User(
        username=username_clean,
        email=email_clean,
        password_hash=hash_password(password),
        role="admin",
        is_active=True,
    )
    db.add(user)
    db.commit()
    return RedirectResponse(url="/admin/login", status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == username.strip()).first()

    authenticated_username = None
    if user and user.is_active and verify_password(password, user.password_hash):
        authenticated_username = user.username
        user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
    elif (
        not db.query(User).first()
        and ADMIN_PASSWORD
        and username.strip() == ADMIN_USERNAME
        and password == ADMIN_PASSWORD
    ):
        authenticated_username = ADMIN_USERNAME

    if not authenticated_username:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_admin_token(authenticated_username)
    response = RedirectResponse("/admin/dashboard/view", status_code=303)
    response.set_cookie(
        key="sol_admin",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=86400,
        path="/",
    )
    return response


@router.get("/logout")
def logout():
    response = RedirectResponse(url="/admin/login", status_code=303)
    response.delete_cookie("sol_admin", path="/")
    return response
