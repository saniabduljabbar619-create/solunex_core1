# API Integration Audit & Breakage Gap (Core-1)

## Current integration surface (mounted routes)

Core-1 currently mounts these API families:

1. **Public developer license API**
   - Prefix: `/api/v1/license`
   - File: `app/api/public_license_api.py`
   - Mounted in: `app/main.py`

2. **Internal/app license API**
   - Prefix: `/license`
   - File: `app/api/license_verify.py`
   - Mounted in: `app/main.py`

3. **Internal order issuance API**
   - Prefix: `/api/internal`
   - Endpoint: `POST /api/internal/orders`
   - File: `app/api/internal_orders.py`

> Note: `app/api/license.py` exists but is not included by `app/main.py` and is effectively a leftover router at runtime.

---

## Security contract in production routes

Both mounted license families enforce:

- **HMAC verification** via `require_hmac`
- **API key check**

### Required HMAC headers

- `X-Solunex-Signature`
- `X-Solunex-Timestamp`
- `X-Solunex-Nonce`

### Signature base string

Server computes signature over:

`timestamp:nonce:METHOD:path:canonical_json_body`

Where:
- `METHOD` is uppercase HTTP method.
- `path` is normalized path (+ query when present).
- Body is canonicalized JSON (sorted keys, compact separators).

### API key header names differ by route family

- `/api/v1/license/*` expects: `X-API-KEY`
- `/license/*` expects: `X-Solunex-Key`

---

## Breakage gap (what can fail today)

## 1) Documentation drift

`README.md` previously described `/api/license/*`; runtime routes are `/api/v1/license/*` and `/license/*`. This has now been updated in the README, but legacy consumers may still rely on the old paths.

**Impact:** clients implementing from README can hit 404s or wrong route contracts.

## 2) Python SDK drift (`solunex_sdk.py`)

Current SDK examples target `/api/license` and do not attach HMAC + required key headers.

**Impact:** calls to secure mounted endpoints fail with `401`/signature errors.

## 3) JS SDK drift (`app/static/js/solunex_sdk.js`)

Current JS SDK:
- Calls endpoint names not present in current backend (`/license/verify`, `/license/bind_device`, `/license/activation_ping`).
- Signs body-only HMAC and only sends `X-Solunex-Signature`.

Server expects timestamp + nonce headers and a different signature base.

**Impact:** failures due to route mismatch and invalid HMAC format.

## 4) Header inconsistency risk

Public vs internal route families use different API key header names.

**Impact:** shared client wrappers can fail on one family unless header mapping is explicit.

## 5) Runtime leftover

`app/api/license.py` is not mounted in `main.py`.

**Impact:** assumed callbacks/features in that file are unavailable at runtime.

## 6) Internal order endpoint auth gap

`/api/internal/orders` in `internal_orders.py` does not enforce API-key/HMAC dependency.

**Impact:** if exposed without perimeter controls, issuance endpoint risk increases.

---

## Migration matrix (old → current)

| Old (docs/legacy clients) | Current target | Notes |
|---|---|---|
| `GET /api/license/check/{key}` | `GET /api/v1/license/check/{key}` or `POST /license/validate` | Public route for simple checks, internal route for app/core flow. |
| `POST /api/license/activate` | `POST /api/v1/license/activate` or `POST /license/activate` | Internal `/license/activate` has richer binding behavior. |
| `POST /api/license/validate` | `POST /api/v1/license/validate` or `POST /license/validate` | Keep payload aligned with selected family. |
| `GET /api/license/info/{key}` | `GET /api/v1/license/info/{key}` | Public info route remains available under v1 prefix. |
| Body-only signature header | Signature + timestamp + nonce | Must follow signer contract exactly. |

---

## Recommended hardening / cleanup order

1. **Unify docs + SDK contracts** around one primary family (recommended: `/api/v1/license/*` for external SDKs).
2. **Update SDKs** to generate server-compatible HMAC (timestamp + nonce + canonical path/body).
3. **Add compatibility aliases** (temporary) only if needed for migration window.
4. **Protect `/api/internal/orders`** with at least API key and optionally HMAC.
5. **Remove or archive unmounted `app/api/license.py`** to reduce operator confusion.
6. **Standardize API-key header naming** or document route-specific requirements clearly.

---

## Leftovers inventory

- `app/api/license.py`: leftover router implementation, not mounted.
- `README.md`: updated to `/api/v1/license`, but downstream integrators may still be using the older `/api/license` contract.
- `solunex_sdk.py`: legacy route contract and no secure headers.
- `app/static/js/solunex_sdk.js`: endpoint and signature scheme mismatch with server signer.
