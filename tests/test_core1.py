# -*- coding: utf-8 -*-
"""End-to-end regression test suite for Solunex Core 1."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time
import uuid

_TMP_DB = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_TMP_DB.close()
_TMP_KEY = tempfile.NamedTemporaryFile(suffix=".key", delete=False)
_TMP_KEY.close()
os.unlink(_TMP_KEY.name)

os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB.name}"
os.environ["AUTO_CREATE_TABLES"] = "1"
os.environ["JWT_SECRET"] = "test-jwt-secret-0123456789abcdef0123456789abcdef"
os.environ["LICENSE_API_KEY"] = "test-license-api-key-0123456789abcdef"
os.environ["HMAC_SECRET"] = "test-hmac-secret-0123456789abcdef"
os.environ["ED25519_KEY_FILE"] = _TMP_KEY.name
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_test_stripe_secret"
os.environ["PAYSTACK_SECRET_KEY"] = "sk_test_paystack_secret"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.utils.offline_license import verify_offline_license  # noqa: E402
from app.utils.signer import canonical_json, compute_signature  # noqa: E402
from config import HMAC_SECRET, LICENSE_API_KEY  # noqa: E402


def _signed_headers(method: str, path: str, body: dict | None = None) -> dict[str, str]:
    raw = canonical_json(json.dumps(body)) if body is not None else ""
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex
    sig = compute_signature(HMAC_SECRET, ts, nonce, method, path, raw)
    return {
        "X-API-KEY": LICENSE_API_KEY,
        "X-SOLUNEX-KEY": LICENSE_API_KEY,
        "X-SOLUNEX-SIGNATURE": sig,
        "X-SOLUNEX-TIMESTAMP": ts,
        "X-SOLUNEX-NONCE": nonce,
        "Content-Type": "application/json",
    }


def test_full_solunex_core1_lifecycle():
    with TestClient(app, follow_redirects=False) as client:
        # 1. Status endpoint
        r = client.get("/api/status")
        assert r.status_code == 200
        assert r.json()["status"] == "solunex_core1"

        # 2. First-run admin bootstrap registration (HTML page + POST)
        reg_page = client.get("/admin/register")
        assert reg_page.status_code == 200
        reg = client.post(
            "/admin/register",
            data={"username": "founder", "email": "founder@solunex.tech", "password": "StrongPassword123!"},
        )
        assert reg.status_code == 303

        # 3. Second registration must be locked (403)
        reg2 = client.post(
            "/admin/register",
            data={"username": "attacker", "email": "evil@example.com", "password": "StrongPassword123!"},
        )
        assert reg2.status_code == 403

        # 4. Admin login page + POST sets `sol_admin` cookie and unlocks admin HTML views
        assert client.get("/admin/login").status_code == 200
        login = client.post(
            "/admin/login",
            data={"username": "founder", "password": "StrongPassword123!"},
        )
        assert login.status_code == 303
        assert "sol_admin" in login.cookies
        client.cookies.set("sol_admin", login.cookies["sol_admin"])
        assert client.get("/admin/dashboard/view").status_code == 200
        assert client.get("/admin/license_bank").status_code == 200

        # 5. Unauthenticated /api/internal/orders must be rejected (401)
        order_payload = {
            "order_id": "ORD-1001",
            "email": "buyer@example.com",
            "name": "Buyer One",
            "product": "RAFAWA-DESKTOP",
            "amount": 99.0,
            "currency": "USD",
            "max_devices": 1,
        }
        unauth = client.post("/api/internal/orders", json=order_payload)
        assert unauth.status_code == 401

        # 6. Authenticated & idempotent order -> license issuance
        hdrs = _signed_headers("POST", "/api/internal/orders", order_payload)
        created = client.post("/api/internal/orders", json=order_payload, headers=hdrs)
        assert created.status_code == 200
        body = created.json()
        assert body["status"] == "ok"
        lic_key = body["license_key"]
        lic_id = body["license_id"]

        # Duplicate order_id returns the exact same license
        hdrs_dup = _signed_headers("POST", "/api/internal/orders", order_payload)
        dup = client.post("/api/internal/orders", json=order_payload, headers=hdrs_dup)
        assert dup.status_code == 200
        assert dup.json()["license_key"] == lic_key
        assert dup.json()["idempotent"] == "order_id"

        # 7. Public API (/api/v1/license/activate + /check + /validate + /info + /api/license alias)
        act1_body = {"license_key": lic_key, "device_id": "PC-001", "app_id": "RAFAWA-DESKTOP"}
        act1 = client.post(
            "/api/v1/license/activate",
            json=act1_body,
            headers=_signed_headers("POST", "/api/v1/license/activate", act1_body),
        )
        assert act1.status_code == 200
        assert act1.json()["activated"] is True
        assert len(act1.json()["bound_devices"]) == 1

        # Second device exceeds max_devices=1 -> 403
        act2_body = {"license_key": lic_key, "device_id": "PC-002", "app_id": "RAFAWA-DESKTOP"}
        act2 = client.post(
            "/api/v1/license/activate",
            json=act2_body,
            headers=_signed_headers("POST", "/api/v1/license/activate", act2_body),
        )
        assert act2.status_code == 403

        # Alias path /api/license/check/{key} works
        chk = client.get(
            f"/api/license/check/{lic_key}",
            headers=_signed_headers("GET", f"/api/license/check/{lic_key}"),
        )
        assert chk.status_code == 200
        assert chk.json()["valid"] is True

        # Internal /license/validate and /license/ping work without AttributeError
        ival_body = {"license_key": lic_key, "device_id": "PC-001", "app_id": "RAFAWA-DESKTOP"}
        ival = client.post(
            "/license/validate",
            json=ival_body,
            headers=_signed_headers("POST", "/license/validate", ival_body),
        )
        assert ival.status_code == 200
        assert ival.json()["valid"] is True

        ping = client.get(
            f"/license/ping/{lic_key}",
            headers=_signed_headers("GET", f"/license/ping/{lic_key}"),
        )
        assert ping.status_code == 200
        assert ping.json()["alive"] is True

        # 8. Ed25519 Offline License export + verification + tamper rejection
        exp = client.get(f"/admin/licenses/{lic_id}/offline-file")
        assert exp.status_code == 200
        token = exp.json()["token"]
        pub_key = exp.json()["public_key_b64"]

        verified = verify_offline_license(token, public_key_b64=pub_key)
        assert verified["valid"] is True
        assert verified["payload"]["license_key"] == lic_key

        tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
        assert verify_offline_license(tampered, public_key_b64=pub_key)["valid"] is False

        # 9. Paystack webhook signature verification + automatic license minting
        ps_event = {
            "event": "charge.success",
            "data": {
                "reference": "REF-9988",
                "amount": 500000,
                "currency": "NGN",
                "customer": {"email": "paystack_buyer@example.com", "first_name": "Musa"},
                "metadata": {"product": "ALG-ERP", "max_devices": 2},
            },
        }
        ps_raw = json.dumps(ps_event).encode("utf-8")
        ps_sig = hmac.new(b"sk_test_paystack_secret", ps_raw, hashlib.sha512).hexdigest()
        ps_bad = client.post("/api/webhooks/paystack", content=ps_raw, headers={"x-paystack-signature": "bad"})
        assert ps_bad.status_code == 401
        ps_ok = client.post("/api/webhooks/paystack", content=ps_raw, headers={"x-paystack-signature": ps_sig})
        assert ps_ok.status_code == 200
        assert ps_ok.json()["status"] == "ok"

        # 10. Stripe webhook signature verification + automatic license minting
        st_event = {
            "id": "evt_123",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_123",
                    "amount_total": 14900,
                    "currency": "usd",
                    "customer_details": {"email": "stripe_buyer@example.com", "name": "Ada"},
                    "metadata": {"product": "SOLUNEX-CORE", "max_devices": "3"},
                }
            },
        }
        st_raw = json.dumps(st_event).encode("utf-8")
        st_ts = str(int(time.time()))
        st_v1 = hmac.new(b"whsec_test_stripe_secret", f"{st_ts}.".encode("utf-8") + st_raw, hashlib.sha256).hexdigest()
        st_ok = client.post(
            "/api/webhooks/stripe",
            content=st_raw,
            headers={"Stripe-Signature": f"t={st_ts},v1={st_v1}"},
        )
        assert st_ok.status_code == 200
        assert st_ok.json()["status"] == "ok"

        # 11. Manual Admin Issue License + .sollic export + License Bank UI polish
        manual = client.post(
            "/admin/licenses/issue",
            json={
                "user_email": "manual_client@example.com",
                "app_name": "alg-erp",
                "customer_name": "A.L.G Investment",
                "days": 365,
                "max_devices": 3,
                "notes": "Issued from License Bank modal",
            },
        )
        assert manual.status_code == 200
        mdata = manual.json()
        assert mdata["status"] == "issued"
        assert mdata["license_key"].startswith("SLX-")
        m_sollic = client.get(f"/admin/licenses/{mdata['id']}/offline-file")
        assert m_sollic.status_code == 200
        assert m_sollic.json()["filename"].endswith(".sollic")

        lb_page = client.get("/admin/license_bank")
        assert lb_page.status_code == 200
        assert "openIssueModal()" in lb_page.text
        assert "downloadSollic(" in lb_page.text
        assert "2026 Solunex Technologies" in lb_page.text
