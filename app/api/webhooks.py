# app/api/webhooks.py
# -*- coding: utf-8 -*-
"""
Payment Provider Webhooks (Stripe & Paystack) -> Automatic Idempotent License Issuance.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.internal_orders import OrderIn, issue_license_for_order
from config import PAYSTACK_SECRET_KEY, STRIPE_WEBHOOK_SECRET, SessionLocal

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _verify_stripe_signature(raw_body: bytes, sig_header: str, secret: str) -> bool:
    """Verify Stripe `Stripe-Signature: t=...,v1=...` HMAC-SHA256 header."""
    if not sig_header or not secret:
        return False
    parts = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip()] = v.strip()
    ts = parts.get("t")
    v1 = parts.get("v1")
    if not ts or not v1:
        return False
    signed = f"{ts}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1)


@router.post("/stripe", response_model=dict)
async def stripe_webhook(
    request: Request,
    stripe_signature: Optional[str] = Header(None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="STRIPE_WEBHOOK_SECRET is not configured")

    raw = await request.body()
    if not _verify_stripe_signature(raw, stripe_signature or "", STRIPE_WEBHOOK_SECRET):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Stripe signature")

    event = json.loads(raw.decode("utf-8"))
    if event.get("type") != "checkout.session.completed":
        return {"status": "ignored", "event_type": event.get("type")}

    obj = (event.get("data") or {}).get("object") or {}
    meta = obj.get("metadata") or {}
    email = (obj.get("customer_details") or {}).get("email") or obj.get("customer_email") or meta.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Missing customer email in Stripe payload")

    order = OrderIn(
        order_id=str(obj.get("id") or event.get("id")),
        email=email,
        name=str((obj.get("customer_details") or {}).get("name") or meta.get("name") or email),
        product=str(meta.get("product") or meta.get("app_id") or "DEFAULT-APP"),
        amount=float(obj.get("amount_total") or 0) / 100.0,
        currency=str(obj.get("currency") or "USD").upper(),
        days=int(meta["days"]) if str(meta.get("days", "")).isdigit() else None,
        max_devices=int(meta["max_devices"]) if str(meta.get("max_devices", "")).isdigit() else 1,
        payment_reference=str(obj.get("payment_intent") or obj.get("id") or ""),
    )
    return issue_license_for_order(db, order)


@router.post("/paystack", response_model=dict)
async def paystack_webhook(
    request: Request,
    x_paystack_signature: Optional[str] = Header(None, alias="x-paystack-signature"),
    db: Session = Depends(get_db),
):
    if not PAYSTACK_SECRET_KEY:
        raise HTTPException(status_code=503, detail="PAYSTACK_SECRET_KEY is not configured")

    raw = await request.body()
    expected = hmac.new(PAYSTACK_SECRET_KEY.encode("utf-8"), raw, hashlib.sha512).hexdigest()
    if not x_paystack_signature or not hmac.compare_digest(expected, x_paystack_signature.strip()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Paystack signature")

    event = json.loads(raw.decode("utf-8"))
    if event.get("event") != "charge.success":
        return {"status": "ignored", "event": event.get("event")}

    data = event.get("data") or {}
    meta = data.get("metadata") or {}
    customer = data.get("customer") or {}
    email = customer.get("email") or meta.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Missing customer email in Paystack payload")

    ref = str(data.get("reference") or data.get("id") or "")
    order = OrderIn(
        order_id=f"PS-{ref}",
        email=email,
        name=str(meta.get("name") or f"{customer.get('first_name') or ''} {customer.get('last_name') or ''}".strip() or email),
        product=str(meta.get("product") or meta.get("app_id") or "DEFAULT-APP"),
        amount=float(data.get("amount") or 0) / 100.0,
        currency=str(data.get("currency") or "NGN").upper(),
        days=int(meta["days"]) if str(meta.get("days", "")).isdigit() else None,
        max_devices=int(meta["max_devices"]) if str(meta.get("max_devices", "")).isdigit() else 1,
        payment_reference=ref,
    )
    return issue_license_for_order(db, order)
