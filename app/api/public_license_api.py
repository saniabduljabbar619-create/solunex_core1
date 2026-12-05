# app/api/public_license_api.py
# -*- coding: utf-8 -*-
"""
External Public License API (HMAC + API-Key protected).
Mounted under /api/v1/license (and aliased at /api/license for SDK compatibility).
"""
from __future__ import annotations

import hmac
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.models.license_model import License, LicenseStatus
from app.models.logs_model import APILog
from app.utils.offline_license import get_public_key_b64, verify_offline_license
from app.utils.signer import require_hmac
from config import LICENSE_API_KEY, SessionLocal

router = APIRouter(tags=["public/license"])


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_api_key(
    x_api_key: Optional[str] = Header(None),
    x_solunex_key: Optional[str] = Header(None),
) -> bool:
    provided = x_api_key or x_solunex_key or ""
    if not LICENSE_API_KEY or not hmac.compare_digest(provided, LICENSE_API_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )
    return True


class ValidateIn(BaseModel):
    license_key: str
    device_id: Optional[str] = None
    app_id: Optional[str] = None


class ActivateIn(BaseModel):
    license_key: str
    device_id: str
    device_meta: Optional[Dict[str, Any]] = None
    meta: Optional[Dict[str, Any]] = None
    app_id: Optional[str] = None


class ValidateOut(BaseModel):
    valid: bool
    status: str
    expires_at: Optional[str]
    bound_devices: Optional[List[Dict[str, Any]]] = None
    message: Optional[str] = None


class OfflineVerifyIn(BaseModel):
    token: str


def log_action(db: Session, user: Optional[str], action: str, details: dict) -> None:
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


@router.get("/public-key", response_model=Dict[str, str])
def offline_public_key():
    """Return the Ed25519 public key (base64) for offline client verification."""
    return {"algorithm": "Ed25519", "public_key_b64": get_public_key_b64()}


@router.post("/offline-verify", response_model=Dict[str, Any])
def offline_verify(payload: OfflineVerifyIn):
    """Verify an Ed25519-signed offline license token."""
    return verify_offline_license(payload.token)


@router.post("/validate", response_model=ValidateOut)
def validate_license(
    payload: ValidateIn,
    request: Request,
    _sig: bool = Depends(require_hmac),
    _ok: bool = Depends(require_api_key),
    db: Session = Depends(get_db),
):
    lic = db.query(License).filter(License.license_key == payload.license_key.strip()).first()
    if not lic:
        return ValidateOut(valid=False, status="not_found", expires_at=None, message="License not found")

    if lic.status == LicenseStatus.revoked:
        return ValidateOut(
            valid=False,
            status="revoked",
            expires_at=lic.expires_at.isoformat() if lic.expires_at else None,
            message="License revoked",
        )

    now = _utcnow_naive()
    if lic.expires_at and lic.expires_at < now:
        return ValidateOut(
            valid=False,
            status="expired",
            expires_at=lic.expires_at.isoformat(),
            message="License expired",
        )

    if payload.app_id and lic.primary_app_id and lic.primary_app_id != payload.app_id:
        return ValidateOut(
            valid=False,
            status="app_mismatch",
            expires_at=lic.expires_at.isoformat() if lic.expires_at else None,
            message="License not valid for this application",
        )

    bound = list(lic.bound_devices or [])
    if payload.device_id and lic.is_bound:
        is_registered = any(d.get("device_id") == payload.device_id for d in bound)
        max_d = int(lic.max_devices or 1)
        if not is_registered and max_d > 0 and len(bound) >= max_d:
            return ValidateOut(
                valid=False,
                status="device_limit_reached",
                expires_at=lic.expires_at.isoformat() if lic.expires_at else None,
                bound_devices=bound,
                message="Max devices reached",
            )

    lic.last_verified = now
    db.commit()
    return ValidateOut(
        valid=True,
        status="active",
        expires_at=lic.expires_at.isoformat() if lic.expires_at else None,
        bound_devices=bound,
    )


@router.post("/activate", response_model=Dict[str, Any])
def activate_license(
    payload: ActivateIn,
    request: Request,
    _sig: bool = Depends(require_hmac),
    _ok: bool = Depends(require_api_key),
    db: Session = Depends(get_db),
):
    lic = db.query(License).filter(License.license_key == payload.license_key.strip()).first()
    if not lic:
        raise HTTPException(status_code=404, detail="License not found")
    if lic.status == LicenseStatus.revoked:
        raise HTTPException(status_code=403, detail="License revoked")

    now = _utcnow_naive()
    if lic.expires_at and lic.expires_at < now:
        raise HTTPException(status_code=403, detail="License expired")
    if payload.app_id and lic.primary_app_id and lic.primary_app_id != payload.app_id:
        raise HTTPException(status_code=403, detail="License not valid for this application")

    bound = list(lic.bound_devices or [])
    meta = payload.meta or payload.device_meta or {}
    existing = next((d for d in bound if d.get("device_id") == payload.device_id), None)

    if existing:
        existing["bound_at"] = now.isoformat()
        if meta:
            existing["meta"] = meta
    else:
        max_d = int(lic.max_devices or 1)
        if max_d > 0 and len(bound) >= max_d:
            raise HTTPException(status_code=403, detail="Max devices reached")
        bound.append({"device_id": payload.device_id, "bound_at": now.isoformat(), "meta": meta})

    lic.bound_devices = bound
    lic.last_verified = now
    lic.status = LicenseStatus.active
    db.commit()

    log_action(
        db,
        user=payload.device_id,
        action="public_activate",
        details={"license_key": lic.license_key, "device_id": payload.device_id, "app_id": payload.app_id},
    )

    return {
        "activated": True,
        "license_key": lic.license_key,
        "bound_devices": bound,
        "max_devices": int(lic.max_devices or 1),
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
    }


@router.get("/check/{license_key}", response_model=ValidateOut)
def check_license(
    license_key: str,
    request: Request,
    _sig: bool = Depends(require_hmac),
    _ok: bool = Depends(require_api_key),
    db: Session = Depends(get_db),
):
    lic = db.query(License).filter(License.license_key == license_key.strip()).first()
    if not lic:
        return ValidateOut(valid=False, status="not_found", expires_at=None, message="License not found")
    if lic.status == LicenseStatus.revoked:
        return ValidateOut(
            valid=False,
            status="revoked",
            expires_at=lic.expires_at.isoformat() if lic.expires_at else None,
            message="License revoked",
        )
    if lic.expires_at and lic.expires_at < _utcnow_naive():
        return ValidateOut(
            valid=False,
            status="expired",
            expires_at=lic.expires_at.isoformat(),
            message="License expired",
        )
    return ValidateOut(
        valid=True,
        status="active",
        expires_at=lic.expires_at.isoformat() if lic.expires_at else None,
        bound_devices=list(lic.bound_devices or []),
    )


@router.get("/info/{license_key}", response_model=Dict[str, Any])
def license_info(
    license_key: str,
    request: Request,
    _sig: bool = Depends(require_hmac),
    _ok: bool = Depends(require_api_key),
    db: Session = Depends(get_db),
):
    lic = db.query(License).filter(License.license_key == license_key.strip()).first()
    if not lic:
        raise HTTPException(status_code=404, detail="License not found")

    bound = list(lic.bound_devices or [])
    return {
        "id": lic.id,
        "license_key": lic.license_key,
        "user_email": lic.user_email,
        "app_id": lic.primary_app_id,
        "primary_app_id": lic.primary_app_id,
        "status": lic.status.value if hasattr(lic.status, "value") else str(lic.status),
        "generated_at": lic.generated_at.isoformat() if lic.generated_at else None,
        "expires_at": lic.expires_at.isoformat() if lic.expires_at else None,
        "is_bound": bool(lic.is_bound),
        "max_devices": int(lic.max_devices or 1),
        "used_devices": len(bound),
        "bound_devices": bound,
    }
