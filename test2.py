#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Solunex Core-1 License API – End-to-End Test Script (Test 2)

Flow:
1. Simulate purchase → license issuance
2. Validate license
3. Activate first device
4. Activate second device (expected fail if max_devices=1)
5. Check license status
6. Fetch full license info
"""

import requests
import json
import hmac
import hashlib
import uuid
import time
import sys

# -------------------------------------------------
# CONFIG
# -------------------------------------------------

BASE_URL = "http://127.0.0.1:8000/api/v1/license"
ORDER_API = "http://127.0.0.1:8000/api/internal/orders"

API_KEY = "r03d814ec2e04c80dc9eb7bf2076d7907b2f1933a9909bee227dd472c531a2dda"
HMAC_SECRET = "1f8c4a41d42b6e7e219a02c9d257fbafc9b171f4a5d8b011bf4dc9a2f03d718a"

TIMEOUT = 10


# -------------------------------------------------
# HMAC SIGNING (DETERMINISTIC)
# -------------------------------------------------

def canonical_json(payload: dict) -> str:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True)

def sign_request(method: str, path: str, body: str = "") -> dict:
    timestamp = str(int(time.time()))
    nonce = uuid.uuid4().hex
    base = f"{timestamp}:{nonce}:{method.upper()}:{path}:{body}"

    signature = hmac.new(
        HMAC_SECRET.encode(),
        base.encode(),
        hashlib.sha256
    ).hexdigest()

    return {
        "x-solunex-timestamp": timestamp,
        "x-solunex-nonce": nonce,
        "x-solunex-signature": signature,
    }


# -------------------------------------------------
# OUTPUT HELPER
# -------------------------------------------------

def pretty_print(title: str, response: requests.Response):
    print(f"\n===== {title} =====")
    print(f"Status: {response.status_code}")
    try:
        print(json.dumps(response.json(), indent=2))
    except Exception:
        print(response.text)


# -------------------------------------------------
# STEP 1: CREATE LICENSE (ORDER)
# -------------------------------------------------

order_payload = {
    "order_id": f"ORDER-TEST-{uuid.uuid4().hex[:8].upper()}",
    "email": "solunexcompany@gmail.com",
    "name": "Solunex Tester",
    "product": "SOL-LAB",
    "amount": 250000.00,
    "currency": "USD",
}

print("\n[STEP 1] Creating new license (purchase simulation)...")

try:
    res = requests.post(ORDER_API, json=order_payload, timeout=TIMEOUT)
    pretty_print("ORDER → LICENSE ISSUED", res)
    res.raise_for_status()
    license_key = res.json().get("license_key")
except Exception as exc:
    print(f"[FATAL] License creation failed: {exc}")
    sys.exit(1)

if not license_key:
    print("[FATAL] No license key returned.")
    sys.exit(1)


# -------------------------------------------------
# STEP 2: VALIDATE LICENSE
# -------------------------------------------------

print("\n[STEP 2] Validating license before activation...")

validate_payload = {"license_key": license_key}
validate_body = canonical_json(validate_payload)
path = "/api/v1/license/validate"

headers = {
    "Content-Type": "application/json",
    "X-API-KEY": API_KEY,
}
headers.update(sign_request("POST", path, validate_body))

res = requests.post(
    BASE_URL + "/validate",
    json=validate_payload,
    headers=headers,
    timeout=TIMEOUT
)
pretty_print("VALIDATE LICENSE", res)


# -------------------------------------------------
# STEP 3: ACTIVATE FIRST DEVICE
# -------------------------------------------------

print("\n[STEP 3] Activating first device...")

device_payload_1 = {
    "license_key": license_key,
    "device_id": "DEVICE-111",
    "meta": {"os": "Windows 11", "cpu": "AMD Ryzen"}
}

activate_body_1 = canonical_json(device_payload_1)
path = "/api/v1/license/activate"

headers = {
    "Content-Type": "application/json",
    "X-API-KEY": API_KEY,
}
headers.update(sign_request("POST", path, activate_body_1))

res = requests.post(
    BASE_URL + "/activate",
    json=device_payload_1,
    headers=headers,
    timeout=TIMEOUT
)
pretty_print("ACTIVATE DEVICE 1", res)


# -------------------------------------------------
# STEP 4: ACTIVATE SECOND DEVICE (EXPECTED FAIL)
# -------------------------------------------------

print("\n[STEP 4] Activating second device (expected failure)...")

device_payload_2 = {
    "license_key": license_key,
    "device_id": "DEVICE-222",
    "meta": {"os": "Windows 10", "cpu": "Intel Core i5"}
}

activate_body_2 = canonical_json(device_payload_2)

headers = {
    "Content-Type": "application/json",
    "X-API-KEY": API_KEY,
}
headers.update(sign_request("POST", path, activate_body_2))

res = requests.post(
    BASE_URL + "/activate",
    json=device_payload_2,
    headers=headers,
    timeout=TIMEOUT
)
pretty_print("ACTIVATE DEVICE 2", res)


# -------------------------------------------------
# STEP 5: CHECK LICENSE
# -------------------------------------------------

print("\n[STEP 5] Checking license status...")

path = f"/api/v1/license/check/{license_key}"
headers = {"X-API-KEY": API_KEY}
headers.update(sign_request("GET", path))

res = requests.get(
    BASE_URL + f"/check/{license_key}",
    headers=headers,
    timeout=TIMEOUT
)
pretty_print("CHECK LICENSE", res)


# -------------------------------------------------
# STEP 6: LICENSE INFO
# -------------------------------------------------

print("\n[STEP 6] Fetching full license info...")

path = f"/api/v1/license/info/{license_key}"
headers = {"X-API-KEY": API_KEY}
headers.update(sign_request("GET", path))

res = requests.get(
    BASE_URL + f"/info/{license_key}",
    headers=headers,
    timeout=TIMEOUT
)
pretty_print("LICENSE INFO", res)

print("\n===== TEST 2 COMPLETE =====\n")
