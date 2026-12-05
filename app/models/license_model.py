# app/models/license_model.py
# -*- coding: utf-8 -*-
from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Enum as SAEnum, Float, Integer, JSON, String

from config import Base


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class LicenseStatus(enum.Enum):
    active = "active"
    revoked = "revoked"
    expired = "expired"


class License(Base):
    __tablename__ = "licenses"

    id = Column(Integer, primary_key=True, index=True)
    license_key = Column(String(64), unique=True, nullable=False, index=True)
    user_email = Column(String(255), nullable=False)

    # Primary app identifier
    primary_app_id = Column(String(100), nullable=True)

    # MySQL/SQLite/Postgres-safe Enum
    status = Column(SAEnum(LicenseStatus, name="licensestatus"), default=LicenseStatus.active, nullable=False)

    generated_at = Column(DateTime, default=_utcnow_naive)
    expires_at = Column(DateTime, nullable=True)
    last_verified = Column(DateTime, nullable=True)

    # Payment info
    order_id = Column(String(100), nullable=True, index=True)
    payment_reference = Column(String(100), nullable=True)
    amount = Column(Float, nullable=True)
    currency = Column(String(10), default="USD", nullable=True)

    # Device binding & seat limits
    is_bound = Column(Boolean, default=True, nullable=False)
    max_devices = Column(Integer, default=1, nullable=False)
    bound_devices = Column(JSON, default=list)

    # Extra metadata (callable default avoids shared mutable dict)
    meta = Column(JSON, default=dict)

    @property
    def app_id(self) -> str | None:
        return self.primary_app_id

    @app_id.setter
    def app_id(self, value: str | None) -> None:
        self.primary_app_id = value
