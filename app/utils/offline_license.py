# app/utils/offline_license.py
# -*- coding: utf-8 -*-
"""
Offline Cryptographic License Signing (Ed25519).

Allows desktop / air-gapped client apps to verify license files completely
offline by embedding only the Ed25519 public key (`GET /api/v1/license/public-key`).
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from config import ED25519_KEY_FILE, ED25519_PRIVATE_KEY_B64

_cached_private_key: Optional[Ed25519PrivateKey] = None


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _get_private_key() -> Ed25519PrivateKey:
    global _cached_private_key
    if _cached_private_key is not None:
        return _cached_private_key

    if ED25519_PRIVATE_KEY_B64:
        raw = base64.b64decode(ED25519_PRIVATE_KEY_B64)
        _cached_private_key = Ed25519PrivateKey.from_private_bytes(raw)
        return _cached_private_key

    key_path = Path(ED25519_KEY_FILE)
    if key_path.exists():
        raw = base64.b64decode(key_path.read_text(encoding="utf-8").strip())
        _cached_private_key = Ed25519PrivateKey.from_private_bytes(raw)
        return _cached_private_key

    # Auto-generate once for zero-config local/Docker startup
    priv = Ed25519PrivateKey.generate()
    raw = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    try:
        key_path.write_text(base64.b64encode(raw).decode("ascii"), encoding="utf-8")
    except OSError:
        pass
    _cached_private_key = priv
    return priv


def get_public_key_b64() -> str:
    pub = _get_private_key().public_key()
    raw = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


def sign_offline_license(payload: Dict[str, Any]) -> str:
    """
    Sign a license payload dict with Ed25519 and return a compact token:
        `SOLLIC1.<base64url(canonical_json)>.<base64url(ed25519_sig)>`
    """
    canonical = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    sig = _get_private_key().sign(canonical)
    return f"SOLLIC1.{_b64url_encode(canonical)}.{_b64url_encode(sig)}"


def verify_offline_license(token: str, public_key_b64: Optional[str] = None) -> Dict[str, Any]:
    """
    Verify an offline Ed25519 license token.
    Returns `{"valid": bool, "payload": dict | None, "reason": str | None}`.
    """
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != "SOLLIC1":
        return {"valid": False, "payload": None, "reason": "Malformed offline license token"}

    try:
        raw_payload = _b64url_decode(parts[1])
        sig = _b64url_decode(parts[2])
        pub_bytes = base64.b64decode(public_key_b64 or get_public_key_b64())
        pub = Ed25519PublicKey.from_public_bytes(pub_bytes)
        pub.verify(sig, raw_payload)
        payload = json.loads(raw_payload.decode("utf-8"))
    except (InvalidSignature, ValueError, TypeError):
        return {"valid": False, "payload": None, "reason": "Invalid cryptographic signature"}

    exp_str = payload.get("expires_at")
    if exp_str:
        try:
            exp_dt = datetime.fromisoformat(exp_str.replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt < datetime.now(timezone.utc):
                return {"valid": False, "payload": payload, "reason": "Offline license expired"}
        except ValueError:
            return {"valid": False, "payload": payload, "reason": "Invalid expires_at timestamp"}

    return {"valid": True, "payload": payload, "reason": None}
