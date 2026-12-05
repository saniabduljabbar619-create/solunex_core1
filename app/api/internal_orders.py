# app/api/internal_orders.py
# -*- coding: utf-8 -*-
"""
Internal Orders -> License Issuance (Idempotent + Email + Authenticated).
Mounted under /api/internal/orders (POST).
"""
from __future__ import annotations

import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models.license_model import License, LicenseStatus
from app.models.logs_model import APILog
from app.utils.mailer import send_email
from app.utils.signer import require_hmac
from config import LICENSE_API_KEY, SessionLocal

router = APIRouter(prefix="/api/internal", tags=["internal/orders"])


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_internal_api_key(
    x_api_key: Optional[str] = Header(None),
    x_solunex_key: Optional[str] = Header(None),
) -> bool:
    provided = x_api_key or x_solunex_key or ""
    if not LICENSE_API_KEY or not hmac.compare_digest(provided, LICENSE_API_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing internal API key",
        )
    return True


class OrderIn(BaseModel):
    order_id: str
    email: str
    name: str
    product: str
    amount: float
    currency: str = "USD"
    callback_url: Optional[str] = None
    days: Optional[int] = None
    max_devices: int = 1
    payment_reference: Optional[str] = None


def _make_key() -> str:
    """Cryptographically secure readable license key: SOL-XXXX-XXXX-XXXX-XX."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    parts = ["".join(secrets.choice(alphabet) for _ in range(size)) for size in (4, 4, 4, 2)]
    return "SOL-" + "-".join(parts)


def log_action(db: Session, user: str, action: str, details: dict) -> None:
    try:
        entry = APILog(
            user=user,
            action=action,
            details=json.dumps(details, default=str),
            timestamp=_utcnow_naive(),
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()


def issue_license_for_order(db: Session, order: OrderIn, send_mail: bool = True) -> dict:
    """
    Shared idempotent license issuance helper used by both `/api/internal/orders`
    and payment webhooks (`/api/webhooks/stripe`, `/api/webhooks/paystack`).
    """
    existing = db.query(License).filter(License.order_id == order.order_id).first()
    if existing:
        return {
            "status": "exists",
            "order_id": existing.order_id,
            "license_key": existing.license_key,
            "expires_at": existing.expires_at.isoformat() if existing.expires_at else None,
            "idempotent": "order_id",
        }

    existing2 = (
        db.query(License)
        .filter(License.user_email == order.email)
        .filter(License.primary_app_id == order.product)
        .filter(License.status != LicenseStatus.revoked)
        .first()
    )
    if existing2:
        return {
            "status": "exists",
            "order_id": existing2.order_id,
            "license_key": existing2.license_key,
            "expires_at": existing2.expires_at.isoformat() if existing2.expires_at else None,
            "idempotent": "email+product",
        }

    days = order.days or (365 * 4)
    now = _utcnow_naive()
    expires_at = now + timedelta(days=days)

    license_key = _make_key()
    for _ in range(10):
        if not db.query(License).filter(License.license_key == license_key).first():
            break
        license_key = _make_key()

    lic = License(
        license_key=license_key,
        user_email=order.email,
        primary_app_id=order.product,
        status=LicenseStatus.active,
        generated_at=now,
        expires_at=expires_at,
        order_id=order.order_id,
        payment_reference=order.payment_reference,
        amount=order.amount,
        currency=order.currency,
        is_bound=True,
        max_devices=max(1, int(order.max_devices or 1)),
        bound_devices=[],
        meta={"customer_name": order.name},
    )

    try:
        db.add(lic)
        db.commit()
        db.refresh(lic)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create license")

    email_sent = False
    if send_mail:
        html_body = f"""
            <h2>Solunex License Issued</h2>
            <p>Hello {order.name},</p>
            <p>Thank you for your purchase of <b>{order.product}</b>.</p>
            <p><b>License Key:</b> {license_key}</p>
            <p><b>Expires At:</b> {expires_at.isoformat()}</p>
            <p>You can activate this license inside the client application.</p>
            <br>
            <p>Regards,<br>Solunex License Core</p>
        """
        try:
            email_sent = bool(send_email(order.email, f"Your {order.product} License", html_body))
        except Exception:
            email_sent = False

    log_action(
        db,
        user=order.email,
        action="order_issue",
        details={
            "order_id": order.order_id,
            "license_key": license_key,
            "email": order.email,
            "product": order.product,
            "amount": order.amount,
            "email_sent": email_sent,
        },
    )

    return {
        "status": "ok",
        "license_id": lic.id,
        "order_id": order.order_id,
        "license_key": license_key,
        "expires_at": expires_at.isoformat(),
        "email_sent": email_sent,
    }


@router.post("/orders", response_model=dict)
def create_order(
    order: OrderIn,
    request: Request,
    _sig: bool = Depends(require_hmac),
    _key: bool = Depends(require_internal_api_key),
    db: Session = Depends(get_db),
):
    """Authenticated, idempotent license issuance endpoint."""
    return issue_license_for_order(db, order)
