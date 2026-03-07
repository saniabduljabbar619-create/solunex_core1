# solunex_sdk.py
# ----------------------------------------
# Solunex Core 1 - Python Client SDK
# Compatible with secured /api/v1/license routes
# ----------------------------------------

import hashlib
import hmac
import json
import platform
import secrets
import subprocess
import time
import uuid

import requests


class SolunexLicenseClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        hmac_secret: str,
        device_id: str = None,
        timeout: int = 6,
        api_key_header: str = "X-API-KEY",
    ):
        """
        base_url example: "http://127.0.0.1:8000/api/v1/license"
        api_key: server LICENSE_API_KEY
        hmac_secret: server HMAC_SECRET
        """
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.device_id = device_id or self._auto_device_id()
        self.api_key = api_key
        self.hmac_secret = hmac_secret
        self.api_key_header = api_key_header

    # ----------------------------------------------------------------------
    # AUTO DETECT SYSTEM DEVICE ID
    # ----------------------------------------------------------------------
    def _auto_device_id(self):
        system = platform.system().lower()

        try:
            if system == "windows":
                return self._get_windows_uuid()
            if system == "linux":
                return self._get_linux_uuid()
            if system == "darwin":
                return self._get_mac_uuid()

        except Exception:
            pass

        return str(uuid.UUID(int=uuid.getnode()))

    def _get_windows_uuid(self):
        try:
            result = subprocess.check_output("wmic csproduct get uuid", shell=True)
            lines = result.decode().split("\n")
            return lines[1].strip()
        except Exception:
            return None

    def _get_linux_uuid(self):
        try:
            with open("/etc/machine-id", "r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception:
            return None

    def _get_mac_uuid(self):
        try:
            cmd = "ioreg -rd1 -c IOPlatformExpertDevice | grep IOPlatformUUID"
            result = subprocess.check_output(cmd, shell=True).decode()
            return result.split('"')[-2]
        except Exception:
            return None

    # ----------------------------------------------------------------------
    # HMAC helpers
    # ----------------------------------------------------------------------
    def _canonical_json(self, payload):
        if payload is None:
            return ""
        return json.dumps(payload, separators=(",", ":"), sort_keys=True)

    def _path_from_url(self, url: str):
        from urllib.parse import urlparse

        parsed = urlparse(url)
        path = parsed.path.rstrip("/") or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        return path

    def _signature(self, timestamp: str, nonce: str, method: str, path: str, body: str):
        base = f"{timestamp}:{nonce}:{method.upper()}:{path}:{body}"
        return hmac.new(self.hmac_secret.encode("utf-8"), base.encode("utf-8"), hashlib.sha256).hexdigest().lower()

    def _signed_headers(self, method: str, url: str, payload=None, extra_headers=None):
        timestamp = str(int(time.time()))
        nonce = secrets.token_hex(16)
        body = self._canonical_json(payload)
        path = self._path_from_url(url)

        headers = {
            self.api_key_header: self.api_key,
            "X-Solunex-Timestamp": timestamp,
            "X-Solunex-Nonce": nonce,
            "X-Solunex-Signature": self._signature(timestamp, nonce, method, path, body),
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    # ----------------------------------------------------------------------
    # INTERNAL HTTP WRAPPER
    # ----------------------------------------------------------------------
    def _request(self, method, path, payload=None):
        url = f"{self.base}{path}"
        headers = self._signed_headers(method, url, payload=payload)

        kwargs = {"headers": headers}
        if payload is not None:
            kwargs["json"] = payload

        try:
            res = requests.request(method, url, timeout=self.timeout, **kwargs)
        except Exception as ex:
            return {"error": True, "detail": str(ex)}

        try:
            data = res.json()
        except Exception:
            data = {"detail": res.text}

        data["_status_code"] = res.status_code
        return data

    # ----------------------------------------------------------------------
    # PUBLIC CLIENT METHODS
    # ----------------------------------------------------------------------

    def check(self, license_key: str):
        """Validate license WITHOUT binding device."""
        return self._request("GET", f"/check/{license_key}")

    def validate(self, license_key: str, meta: dict = None):
        """POST validate + metadata (optional)."""
        payload = {
            "license_key": license_key,
            "device_id": self.device_id,
            "meta": meta or {},
        }
        return self._request("POST", "/validate", payload=payload)

    def activate(self, license_key: str, meta: dict = None):
        """Bind/Activate device to this license."""
        payload = {
            "license_key": license_key,
            "device_id": self.device_id,
            "meta": meta or {},
        }
        return self._request("POST", "/activate", payload=payload)

    def info(self, license_key: str):
        """Get general license information."""
        return self._request("GET", f"/info/{license_key}")


if __name__ == "__main__":
    BASE = "http://127.0.0.1:8000/api/v1/license"
    KEY = "SOL-W56J-UPH1-N3YG-2B9R-EA"

    sdk = SolunexLicenseClient(
        base_url=BASE,
        api_key="YOUR_LICENSE_API_KEY",
        hmac_secret="YOUR_HMAC_SECRET",
    )

    print("\n--- Device ID:", sdk.device_id)
    print("\n1) Validate BEFORE activation")
    print(json.dumps(sdk.check(KEY), indent=4))
