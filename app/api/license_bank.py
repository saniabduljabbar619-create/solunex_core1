# app/api/license_bank.py
# -*- coding: utf-8 -*-
"""
License Bank API (Admin)
------------------------
Provides administrative endpoints to list / search / view / revoke / renew
and manage licenses stored in the system.

Mount under /admin/licenses (this router uses admin auth if available).
"""

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import or_
from typing import Optional
from datetime import datetime, timedelta
import csv
import io
import json

from config import SessionLocal
from app.models.license_model import License, LicenseStatus
from app.models.logs_model import APILog
from app.utils.auth import get_current_admin

router = APIRouter(prefix="/admin/licenses", tags=["admin/licenses"])


# ---- DB dependency -------------------------------------------------------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---- Pydantic schemas ----------------------------------------------------
class RevokeIn(BaseModel):
    reason: Optional[str] = None


class RenewIn(BaseModel):
    extend_days: int = 365


class UpdateLicenseIn(BaseModel):
    user_email: Optional[str] = None
    app_name: Optional[str] = None
    expires_at: Optional[datetime] = None


class IssueLicenseIn(BaseModel):
    user_email: str
    app_name: str
    customer_name: Optional[str] = None
    days: int = 365
    max_devices: int = 1
    notes: Optional[str] = None


# ---- Utilities -----------------------------------------------------------
def log_action(db: Session, user: Optional[str], action: str, details: dict):
    try:
        entry = APILog(
            user=user,
            action=action,
            details=json.dumps(details, default=str),
            timestamp=datetime.utcnow()
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()


# --------------------------------------------------------------------------
# SPECIAL ROUTES FIRST
# --------------------------------------------------------------------------

@router.post("/issue", response_model=dict)
def issue_license_manual(
    payload: IssueLicenseIn,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin),
):
    """Manually issue a new license from the Admin License Bank UI."""
    import secrets

    email = (payload.user_email or "").strip().lower()
    app_id = (payload.app_name or "").strip()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid user_email is required.")
    if not app_id:
        raise HTTPException(status_code=400, detail="app_name is required.")

    days = max(1, min(int(payload.days or 365), 36500))
    max_devices = max(1, min(int(payload.max_devices or 1), 1000))

    def _gen_key() -> str:
        raw = secrets.token_hex(8).upper()
        return f"SLX-{raw[0:4]}-{raw[4:8]}-{raw[8:12]}-{raw[12:16]}"

    license_key = _gen_key()
    for _ in range(10):
        if not db.query(License).filter(License.license_key == license_key).first():
            break
        license_key = _gen_key()

    now = datetime.utcnow()
    expires_at = now + timedelta(days=days)
    meta = {}
    if payload.customer_name and payload.customer_name.strip():
        meta["customer_name"] = payload.customer_name.strip()
    if payload.notes and payload.notes.strip():
        meta["notes"] = payload.notes.strip()
    meta["issued_by"] = _admin

    lic = License(
        license_key=license_key,
        user_email=email,
        primary_app_id=app_id,
        status=LicenseStatus.active,
        generated_at=now,
        expires_at=expires_at,
        is_bound=True,
        max_devices=max_devices,
        bound_devices=[],
        meta=meta,
    )
    db.add(lic)
    try:
        db.commit()
        db.refresh(lic)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to issue license.")

    log_action(
        db,
        user=_admin,
        action="license_issue_manual",
        details={
            "id": lic.id,
            "license_key": lic.license_key,
            "user_email": email,
            "app_name": app_id,
            "days": days,
            "max_devices": max_devices,
        },
    )

    return {
        "status": "issued",
        "id": lic.id,
        "license_key": lic.license_key,
        "user_email": lic.user_email,
        "app_name": lic.primary_app_id,
        "max_devices": lic.max_devices,
        "generated_at": lic.generated_at.isoformat() if lic.generated_at else None,
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
    }


@router.post("/by_key/revoke", response_model=dict)
def revoke_by_key(
    license_key: str = Query(...),
    reason: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.license_key == license_key).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    L.status = LicenseStatus.revoked
    try:
        db.commit()
    except:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to revoke license")

    log_action(
        db, user=_admin, action="license_revoke_by_key",
        details={"license_key": license_key, "reason": reason}
    )

    return {"status": "revoked", "license_key": license_key, "reason": reason or ""}


@router.get("/by_key/{license_key}", response_model=dict)
def get_by_key(
    license_key: str,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.license_key == license_key).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    log_action(db, user=_admin, action="license_view_by_key", details={"license_key": license_key})

    return {
        "id": L.id,
        "license_key": L.license_key,
        "user_email": L.user_email,
        "app_name": L.primary_app_id,
        "status": L.status.value,
        "generated_at": L.generated_at.isoformat() if L.generated_at else None,
        "expires_at": L.expires_at.isoformat() if L.expires_at else None,
    }


@router.get("/export", response_class=StreamingResponse)
def export_csv(
    request: Request,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    query = db.query(License)
    if status:
        try:
            st = LicenseStatus(status)
            query = query.filter(License.status == st)
        except:
            raise HTTPException(status_code=400, detail="Invalid status filter.")

    items = query.order_by(License.generated_at.desc()).all()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "id", "license_key", "user_email", "app_name", "status",
        "generated_at", "expires_at", "order_id", "payment_reference",
        "amount", "currency"
    ])

    for L in items:
        writer.writerow([
            L.id,
            L.license_key,
            L.user_email,
            L.primary_app_id,
            L.status.value,
            L.generated_at.isoformat() if L.generated_at else "",
            L.expires_at.isoformat() if L.expires_at else "",
            L.order_id or "",
            L.payment_reference or "",
            L.amount or "",
            L.currency or "",
        ])

    buffer.seek(0)
    filename = f"licenses_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"

    log_action(db, user=_admin, action="licenses_export", details={"count": len(items)})

    return StreamingResponse(
        buffer,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


# --------------------------------------------------------------------------
# MAIN LIST
# --------------------------------------------------------------------------

@router.get("")
def list_licenses_no_slash(
    request: Request,
    page: int = Query(1),
    per_page: int = Query(20),
    status: Optional[str] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    return list_licenses(request, page, per_page, status, q, db, _admin)


@router.get("/", response_model=dict)
def list_licenses(
    request: Request,
    page: int = Query(1),
    per_page: int = Query(20),
    status: Optional[str] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    query = db.query(License)

    if status:
        try:
            st = LicenseStatus(status)
            query = query.filter(License.status == st)
        except:
            raise HTTPException(status_code=400, detail="Invalid status filter.")

    if q:
        q_like = f"%{q}%"
        query = query.filter(
            or_(
                License.user_email.ilike(q_like),
                License.primary_app_id.ilike(q_like),
                License.license_key.ilike(q_like)
            )
        )

    total = query.count()
    items = (
        query.order_by(License.generated_at.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    results = []
    for L in items:
        results.append({
            "id": L.id,
            "license_key": L.license_key,
            "user_email": L.user_email,
            "app_name": L.primary_app_id,
            "status": L.status.value,
            "generated_at": L.generated_at.isoformat() if L.generated_at else None,
            "expires_at": L.expires_at.isoformat() if L.expires_at else None,
            "order_id": L.order_id,
            "payment_reference": L.payment_reference,
            "amount": L.amount,
            "currency": L.currency,
        })

    log_action(
        db, user=_admin, action="licenses_list",
        details={"page": page, "per_page": per_page, "q": q, "status": status}
    )

    return {"total": total, "page": page, "per_page": per_page, "items": results}


# --------------------------------------------------------------------------
# NUMERIC-ID ROUTES (placed last)
# --------------------------------------------------------------------------

@router.get("/{license_id}", response_model=dict)
def get_license(
    license_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.id == license_id).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    log_action(db, user=_admin, action="license_view", details={"id": license_id})

    return {
        "id": L.id,
        "license_key": L.license_key,
        "user_email": L.user_email,
        "app_name": L.primary_app_id,
        "status": L.status.value,
        "generated_at": L.generated_at.isoformat() if L.generated_at else None,
        "expires_at": L.expires_at.isoformat() if L.expires_at else None,
        "order_id": L.order_id,
        "payment_reference": L.payment_reference,
        "amount": L.amount,
        "currency": L.currency,
    }


@router.post("/{license_id}/revoke", response_model=dict)
def revoke_license(
    license_id: int,
    payload: RevokeIn,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.id == license_id).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    L.status = LicenseStatus.revoked

    try:
        db.commit()
    except:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to revoke license")

    log_action(
        db, user=_admin, action="license_revoke",
        details={"id": license_id, "reason": payload.reason}
    )

    return {"status": "revoked", "id": license_id, "reason": payload.reason or ""}


@router.post("/{license_id}/renew", response_model=dict)
def renew_license(
    license_id: int,
    payload: RenewIn,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.id == license_id).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    base = L.expires_at or datetime.utcnow()
    new_expiry = base + timedelta(days=payload.extend_days)

    L.expires_at = new_expiry
    L.status = LicenseStatus.active

    try:
        db.commit()
    except:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to renew license")

    log_action(
        db, user=_admin, action="license_renew",
        details={"id": license_id, "extend_days": payload.extend_days}
    )

    return {"status": "renewed", "id": license_id, "expires_at": new_expiry.isoformat()}


@router.put("/{license_id}", response_model=dict)
def update_license(
    license_id: int,
    payload: UpdateLicenseIn,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.id == license_id).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    changed = {}

    if payload.user_email and payload.user_email != L.user_email:
        changed["user_email"] = {"from": L.user_email, "to": payload.user_email}
        L.user_email = payload.user_email

    if payload.app_name and payload.app_name != L.primary_app_id:
        changed["app_id"] = {"from": L.primary_app_id, "to": payload.app_name}
        L.primary_app_id = payload.app_name

    if payload.expires_at:
        old = L.expires_at.isoformat() if L.expires_at else None
        changed["expires_at"] = {"from": old, "to": payload.expires_at.isoformat()}
        L.expires_at = payload.expires_at

    try:
        db.commit()
    except:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update license")

    log_action(
        db, user=_admin, action="license_update",
        details={"id": license_id, "changes": changed}
    )

    return {"status": "updated", "id": license_id, "changes": changed}


@router.delete("/{license_id}", response_model=dict)
def delete_license(
    license_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin)
):
    L = db.query(License).filter(License.id == license_id).first()

    if not L:
        raise HTTPException(status_code=404, detail="License not found")

    try:
        db.delete(L)
        db.commit()
    except:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete license")

    log_action(db, user=_admin, action="license_delete", details={"id": license_id})
    return {"status": "deleted", "id": license_id}


@router.get("/{license_id}/offline-file", response_model=dict)
def export_offline_license(
    license_id: int,
    db: Session = Depends(get_db),
    _admin: str = Depends(get_current_admin),
):
    """Issue an Ed25519-signed offline `.sollic` token for air-gapped client apps."""
    from app.utils.offline_license import get_public_key_b64, sign_offline_license

    lic = db.query(License).filter(License.id == license_id).first()
    if not lic:
        raise HTTPException(status_code=404, detail="License not found")
    if lic.status == LicenseStatus.revoked:
        raise HTTPException(status_code=403, detail="Cannot export offline file for revoked license")

    payload = {
        "license_key": lic.license_key,
        "user_email": lic.user_email,
        "app_id": lic.primary_app_id,
        "max_devices": int(lic.max_devices or 1),
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
        "status": lic.status.value if hasattr(lic.status, "value") else str(lic.status),
    }
    token = sign_offline_license(payload)
    log_action(db, user=_admin, action="license_offline_export", details={"id": license_id})
    return {
        "license_key": lic.license_key,
        "filename": f"{lic.license_key}.sollic",
        "token": token,
        "public_key_b64": get_public_key_b64(),
    }
