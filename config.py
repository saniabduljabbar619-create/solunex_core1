# -*- coding: utf-8 -*-
"""
Solunex Core 1 — Environment-Driven Configuration.

Loads settings from `.env` (if present) and process environment variables.
Never hardcode production secrets in this file.
"""
from __future__ import annotations

import os
import secrets
import urllib.parse
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# Load .env from project root if present
_ENV_PATH = Path(__file__).resolve().parent / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH)


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _build_database_url() -> str:
    explicit = (os.environ.get("DATABASE_URL") or "").strip()
    if explicit:
        return explicit

    db_host = (os.environ.get("DB_HOST") or "").strip()
    if db_host:
        db_user = os.environ.get("DB_USER", "solunex")
        db_pass = urllib.parse.quote_plus(os.environ.get("DB_PASS", ""))
        db_port = os.environ.get("DB_PORT", "3306")
        db_name = os.environ.get("DB_NAME", "solunex_core1")
        return f"mysql+pymysql://{db_user}:{db_pass}@{db_host}:{db_port}/{db_name}"

    # Zero-config local default so buyers can run & test in 10 seconds
    return "sqlite:///./solunex_core1.db"


SQLALCHEMY_DATABASE_URL = _build_database_url()

_engine_kwargs: dict = {"pool_pre_ping": True, "echo": _bool_env("DB_ECHO", False)}
if SQLALCHEMY_DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(SQLALCHEMY_DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# --------------------------------------------------------
# Security & Auth (override in .env for production!)
# --------------------------------------------------------
ENV = (os.environ.get("ENV") or "development").strip().lower()
AUTO_CREATE_TABLES = _bool_env("AUTO_CREATE_TABLES", default=(ENV != "production"))
COOKIE_SECURE = _bool_env("COOKIE_SECURE", default=(ENV == "production"))

JWT_SECRET = os.environ.get("JWT_SECRET") or secrets.token_hex(32)
JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256")
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")  # optional bootstrap fallback

LICENSE_API_KEY = os.environ.get("LICENSE_API_KEY") or secrets.token_hex(32)
HMAC_SECRET = os.environ.get("HMAC_SECRET") or secrets.token_hex(32)
HMAC_TIMESTAMP_TOLERANCE = int(os.environ.get("HMAC_TIMESTAMP_TOLERANCE", "60"))
HMAC_NONCE_TTL = int(os.environ.get("HMAC_NONCE_TTL", "120"))
HMAC_ALLOW_LOCAL_BYPASS = _bool_env("HMAC_ALLOW_LOCAL_BYPASS", False)
REDIS_URL = (os.environ.get("REDIS_URL") or "").strip() or None

# --------------------------------------------------------
# Offline Ed25519 License Signing
# --------------------------------------------------------
ED25519_PRIVATE_KEY_B64 = (os.environ.get("ED25519_PRIVATE_KEY_B64") or "").strip()
ED25519_KEY_FILE = os.environ.get("ED25519_KEY_FILE", ".solunex_ed25519.key")

# --------------------------------------------------------
# Payment Webhooks (Stripe & Paystack)
# --------------------------------------------------------
STRIPE_WEBHOOK_SECRET = (os.environ.get("STRIPE_WEBHOOK_SECRET") or "").strip()
PAYSTACK_SECRET_KEY = (os.environ.get("PAYSTACK_SECRET_KEY") or "").strip()

# --------------------------------------------------------
# SMTP Email Delivery
# --------------------------------------------------------
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
