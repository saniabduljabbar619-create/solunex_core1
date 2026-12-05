# -*- coding: utf-8 -*-
"""
Solunex Core 1 — Self-Hosted Software License Control Server.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from config import AUTO_CREATE_TABLES, Base, SessionLocal, engine

# Register all ORM models before create_all
import app.models.admin_override_model  # noqa: F401
import app.models.entitlement_model  # noqa: F401
import app.models.installation_model  # noqa: F401
import app.models.installer_session_model  # noqa: F401
import app.models.license_model  # noqa: F401
import app.models.logs_model  # noqa: F401
import app.models.service_model  # noqa: F401
from app.models.user_model import User

from app.api import services as services_module
from app.api.admin_auth import router as admin_auth_router
from app.api.analytics import router as analytics_router
from app.api.announcements import router as announcements_router
from app.api.dashboard import router as dashboard_router
from app.api.internal_orders import router as internal_orders_router
from app.api.license_bank import router as license_bank_router
from app.api.license_verify import router as license_verify_router
from app.api.public_license_api import router as public_license_router
from app.api.services import router as services_router
from app.api.users import router as users_router
from app.api.webhooks import router as webhooks_router
from app.utils.auth import get_current_admin


@asynccontextmanager
async def lifespan(application: FastAPI):
    if AUTO_CREATE_TABLES:
        Base.metadata.create_all(bind=engine)
    services_module.register_background_daemon(application)
    try:
        yield
    finally:
        services_module.stop_services_daemon()


app = FastAPI(
    title="Solunex Core 1 — License Control Server",
    version="1.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

# 1. Admin auth & dashboard
app.include_router(admin_auth_router)
app.include_router(dashboard_router)

# 2. Admin functional APIs
app.include_router(users_router)
app.include_router(announcements_router)
app.include_router(license_bank_router)
app.include_router(analytics_router)
app.include_router(services_router)
app.include_router(internal_orders_router)

# 3. Payment webhooks (Stripe & Paystack)
app.include_router(webhooks_router)

# 4. Internal license API (Core-2 -> Core-1)
app.include_router(license_verify_router)

# 5. Public developer API (mounted at /api/v1/license and aliased at /api/license)
app.include_router(public_license_router, prefix="/api/v1/license")
app.include_router(public_license_router, prefix="/api/license", include_in_schema=False)


@app.get("/login", include_in_schema=False)
def login_redirect():
    return RedirectResponse(url="/admin/login", status_code=303)


@app.get("/register", include_in_schema=False)
def register_redirect():
    return RedirectResponse(url="/admin/register", status_code=303)


@app.get("/", include_in_schema=False)
def root_redirect(request: Request):
    db: Session = SessionLocal()
    try:
        admin_exists = db.query(User).first() is not None
    finally:
        db.close()

    if not admin_exists:
        return RedirectResponse(url="/admin/register", status_code=303)
    return RedirectResponse(url="/admin/login", status_code=303)


@app.get("/admin/dashboard", include_in_schema=False)
def dashboard_redirect():
    return RedirectResponse(url="/admin/dashboard/view", status_code=303)


@app.get("/admin/dashboard/view", response_class=HTMLResponse)
def dashboard_page(request: Request, _admin: str = Depends(get_current_admin)):
    return templates.TemplateResponse(request=request, name="dashboard.html", context={})


@app.get("/admin/posting", include_in_schema=False)
def posting_page(request: Request, _admin: str = Depends(get_current_admin)):
    return templates.TemplateResponse(request=request, name="posting.html", context={})


@app.get("/admin/license_bank", response_class=HTMLResponse)
def license_bank_page(request: Request, _admin: str = Depends(get_current_admin)):
    return templates.TemplateResponse(request=request, name="license_bank.html", context={})


@app.get("/admin/services/view", response_class=HTMLResponse)
def services_page(request: Request, _admin: str = Depends(get_current_admin)):
    return templates.TemplateResponse(request=request, name="services.html", context={})


@app.get("/api/status", tags=["system"])
def root_status():
    return {"status": "solunex_core1", "version": "1.1.0", "message": "License control server running"}
