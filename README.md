# Solunex Core 1 — Self-Hosted Software License Control Server

A lightweight, self-hosted **Software Licensing, Device-Binding, and Offline Ed25519 Verification Server** built with FastAPI + SQLAlchemy (Python 3.10–3.13 compatible).

Drop it onto any \$5 VPS or run locally with SQLite, MySQL, or PostgreSQL — no recurring per-seat fees.

---

## Features

- **HMAC-SHA256 Request Signing + Nonce Replay Protection** (`X-SOLUNEX-SIGNATURE`, `X-SOLUNEX-TIMESTAMP`, `X-SOLUNEX-NONCE`, `X-API-KEY`)
- **Device Binding & Seat Limits** (`max_devices` enforcement, per-device metadata, renewal & revocation)
- **Offline Cryptographic License Files (Ed25519)** — issue `.sollic` tokens via `GET /admin/licenses/{id}/offline-file` and verify completely offline using `GET /api/v1/license/public-key`
- **Automatic Payment Webhooks** — ready-made signature-verified `POST /api/webhooks/stripe` and `POST /api/webhooks/paystack` endpoints that idempotently mint & email licenses on payment success
- **Admin Dashboard UI** — first-run bootstrap registration (automatically locked after the first admin is created), License Bank, Analytics, Announcements, and Service Monitor
- **Python & JavaScript SDKs** included under `app/static/python/solunex_sdk.py` and `app/static/js/solunex_sdk.js`

---

## 60-Second Quickstart

### Option 1: Docker Compose (Recommended)
```bash
cp .env.example .env
# Edit .env and set JWT_SECRET, LICENSE_API_KEY, and HMAC_SECRET
docker compose up -d --build
```
Open `http://127.0.0.1:8000` to create your first admin account (registration locks automatically afterward).

### Option 2: Local Python (3.10 – 3.13)
```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .\.venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```
Interactive OpenAPI docs are available at `http://127.0.0.1:8000/docs`.

---

## Key API Endpoints

| Method | Endpoint | Auth | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/status` | Public | Health check |
| `GET` | `/api/v1/license/public-key` | Public | Ed25519 public key for offline client verification |
| `POST` | `/api/v1/license/offline-verify` | Public | Verify an Ed25519 `.sollic` offline token |
| `GET` | `/api/v1/license/check/{key}` | HMAC + API Key | Check license status without binding |
| `POST` | `/api/v1/license/validate` | HMAC + API Key | Validate license + optional `app_id`/`device_id` |
| `POST` | `/api/v1/license/activate` | HMAC + API Key | Bind a device (enforces `max_devices`) |
| `GET` | `/api/v1/license/info/{key}` | HMAC + API Key | Detailed license metadata & bound devices |
| `POST` | `/api/internal/orders` | HMAC + API Key | Idempotent order -> license minting + email |
| `POST` | `/api/webhooks/stripe` | Stripe Signature | Auto-issue license on `checkout.session.completed` |
| `POST` | `/api/webhooks/paystack` | Paystack HMAC | Auto-issue license on `charge.success` |
| `GET` | `/admin/licenses/{id}/offline-file` | Admin Cookie | Export Ed25519-signed `.sollic` offline file |

> **Compatibility Alias:** All `/api/v1/license/*` routes are also accessible under `/api/license/*`.

---

## Running Tests

```bash
pip install pytest httpx
pytest -q
```
