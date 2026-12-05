# app/api/license.py
# -*- coding: utf-8 -*-
"""
License Issuance API - improved and production-focused
"""

from fastapi import APIRouter, Depends, Request, BackgroundTasks, HTTPException
from pydantic import BaseModel, EmailStr, HttpUrl
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timedelta
from typing import Optional
import json
import traceback
import requests
import time

from config import SessionLocal
from app.models.license_model import License, LicenseStatus
from app.models.logs_model import APILog
from app.utils.generator import generate_license_key
from app.utils.mailer import send_email, SMTP_USER

router = APIRouter(prefix="/api/internal", tags=["internal"])


# -----------------------------------------------------
# DB session dependency
# -----------------------------------------------------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# -----------------------------------------------------
# Incoming request schema
# -----------------------------------------------------
class OrderPayload(BaseModel):
    order_id: Optional[str]
    email: EmailStr
    name: Optional[str] = None
    product: str
    payment_reference: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = "USD"
    callback_url: Optional[HttpUrl] = None  # optional callback for Core2


# -----------------------------------------------------
# Logging utilities
# -----------------------------------------------------
def log_api(db: Session, endpoint: str, payload: dict, status_code: int, ip: Optional[str] = None, error: Optional[str] = None):
    try:
        entry = APILog(
            user=payload.get("email"),
            action=f"{endpoint} [{status_code}]",
            details=json.dumps({"payload": payload, "error": error}, default=str),
            timestamp=datetime.utcnow()
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()


def log_license_event(db: Session, license_obj: License, event_type: str, description: Optional[str] = None):
    try:
        details = {"license_key": license_obj.license_key, "event": event_type, "desc": description}
        entry = APILog(
            user=license_obj.user_email,
            action=f"license_{event_type}",
            details=json.dumps(details, default=str),
            timestamp=datetime.utcnow()
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()


# -----------------------------------------------------
# Background helpers
# -----------------------------------------------------
def _bg_send_license_email(email: str, license_key: str, product: str):
    subject = f"Your {product} License from Solunex"
    body = f"""
    <p>Hello,</p>
    <p>Thank you for your purchase.</p>
    <p>Your license has been successfully issued.</p>
    <p><b>License Key:</b> {license_key}</p>
    <p>Please keep it safe. Use it to activate your Solunex product.</p>
    <br>
    <p>Warm regards,<br><b>Solunex Core Team</b></p>
    """
    try:
        send_email(email, subject, body)
    except Exception as e:
        print(f"[MAIL ERROR] Failed to send license email to {email}: {e}")


def _bg_callback_to_core(callback_url: str, payload: dict):
    try:
        resp = requests.post(callback_url, json=payload, timeout=8)
        print(f"Callback to core2 {callback_url} status: {resp.status_code}")
    except Exception as e:
        print(f"[CALLBACK ERROR] Failed to callback to core2: {e}")


# -----------------------------------------------------
# Main Issuance Endpoint (Future-Proof)
# -----------------------------------------------------
@router.post("/orders")
def create_order(
    payload: OrderPayload,
    background: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Process license issuance for a given order.

    Idempotency rules:
      1) If order_id exists → return existing license.
      2) If email + product already has active license → return it.
    
    Features:
      - Automatic retries for DB commits.
      - Unique license generation with collision check.
      - Background email & callback support.
      - Full debug logging.
    """
    try:
        # ---------------------------
        # STEP 1: Check for existing license (idempotency)
        # ---------------------------
        print("[INFO] Checking for existing license...")
        existing = None
        if payload.order_id:
            existing = db.query(License).filter(License.order_id == payload.order_id).first()

        if not existing:
            existing = (
                db.query(License)
                .filter(License.user_email == payload.email)
                .filter(License.primary_app_id == payload.product)
                .filter(License.status == LicenseStatus.active)
                .first()
            )

        if existing:
            print(f"[INFO] License already exists: {existing.license_key}")
            log_api(db, "/api/internal/orders", payload.dict(), 200, request.client.host)
            return {
                "status": "already_issued",
                "license_key": existing.license_key,
                "issued_at": existing.generated_at.isoformat() if existing.generated_at else None
            }

        # ---------------------------
        # STEP 2: Generate unique license key
        # ---------------------------
        print("[INFO] Generating new license key...")
        max_gen_retries = 10
        max_db_retries = 3
        license_key = None
        new_license = None

        for gen_attempt in range(max_gen_retries):
            candidate = generate_license_key(prefix="SOL", length=16)
            if db.query(License).filter(License.license_key == candidate).first():
                print(f"[WARN] License key collision on attempt {gen_attempt + 1}: {candidate}")
                continue

            expires_at = datetime.utcnow() + timedelta(days=365)
            new_license = License(
                license_key=candidate,
                user_email=payload.email,
                primary_app_id=payload.product,
                status=LicenseStatus.active,
                generated_at=datetime.utcnow(),
                expires_at=expires_at,
                order_id=payload.order_id,
                payment_reference=payload.payment_reference,
                amount=payload.amount,
                currency=payload.currency,
            )

            # ---------------------------
            # STEP 2a: Commit DB with retries
            # ---------------------------
            committed = False
            for db_attempt in range(max_db_retries):
                try:
                    db.add(new_license)
                    db.commit()
                    db.refresh(new_license)
                    committed = True
                    license_key = candidate
                    print(f"[DB COMMIT] License created successfully: {license_key} (attempt {db_attempt + 1})")
                    break
                except IntegrityError as ie:
                    db.rollback()
                    print(f"[DB ERROR] IntegrityError on attempt {db_attempt + 1}: {ie}")
                    time.sleep(0.1 * (db_attempt + 1))
                except Exception as e:
                    db.rollback()
                    print(f"[DB ERROR] Unexpected exception on attempt {db_attempt + 1}: {e}")
                    traceback.print_exc()
                    raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

            if committed:
                break

        if not license_key:
            print("[DB ERROR] Could not generate a unique license key after max retries")
            raise HTTPException(
                status_code=500,
                detail="Unable to generate unique license key after retries"
            )

        # ---------------------------
        # STEP 3: Logging + Background tasks
        # ---------------------------
        print(f"[INFO] Logging license issuance: {license_key}")
        log_license_event(db, new_license, "issued", description="Issued by API /orders")

        # Send license email
        background.add_task(_bg_send_license_email, payload.email, license_key, payload.product)

        # Trigger callback if provided
        if payload.callback_url:
            callback_payload = {
                "status": "issued",
                "order_id": payload.order_id,
                "license_key": license_key,
                "email": payload.email,
                "issued_at": new_license.generated_at.isoformat(),
            }
            background.add_task(_bg_callback_to_core, str(payload.callback_url), callback_payload)

        # Log API success
        log_api(db, "/api/internal/orders", payload.dict(), 201, request.client.host)
        print(f"[INFO] License issuance completed successfully: {license_key}")

        # ---------------------------
        # STEP 4: Return response
        # ---------------------------
        return {
            "status": "issued",
            "license_key": license_key,
            "issued_at": new_license.generated_at.isoformat(),
            "expires_at": new_license.expires_at.isoformat(),
        }

    except HTTPException:
        raise

    except Exception as e:
        db.rollback()
        print("[ERROR] Unhandled exception during license issuance:")
        traceback.print_exc()
        log_api(db, "/api/internal/orders", payload.dict(), 500, request.client.host, error=str(e))
        # Return detailed error temporarily for debugging
        return {"status": "error", "message": str(e), "type": type(e).__name__}


# -----------------------------------------------------
# Test Mail Endpoint
# -----------------------------------------------------
@router.post("/test-mail")
def test_mail(request: Request, db: Session = Depends(get_db)):
    """
    Verify SMTP email sending to configured SMTP_USER.
    """
    test_subject = "Solunex Core1 | Mailer Test"
    test_body = """
    <h2>✅ Solunex Mailer Test Successful</h2>
    <p>If you received this message, your SMTP settings are valid.</p>
    """

    try:
        result = send_email(to_email=SMTP_USER, subject=test_subject, html_body=test_body)
        if result:
            log_api(db, "/api/internal/test-mail", {"message": "Mailer test success"}, 200, request.client.host)
            return {"status": "success", "message": "Test email sent successfully."}
        else:
            raise HTTPException(status_code=500, detail="Email sending failed.")
    except Exception as e:
        log_api(db, "/api/internal/test-mail", {"error": str(e)}, 500, request.client.host)
        raise HTTPException(status_code=500, detail=f"Error: {e}")