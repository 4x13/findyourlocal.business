#!/usr/bin/env python3
"""Builds site/data/memberships.json: the list of businesses that have paid and are active.

Runs on GitHub Actions (.github/workflows/memberships.yml) in the public repo 4x13/findyourlocal.business. For every Business record in the
CloudKit public database it:

1. Checks the record belongs to the iCloud user who created it (record name = "business" + creator).
2. Reads the App Store transaction ID the business app saved on the record.
3. Asks Apple's App Store Server API for that subscription's status, directly, so nothing the
   app writes can fake it.
4. Checks Apple's transaction is for our app and product, and that its appAccountToken matches
   this business. The app sets that token at checkout, so a receipt can't be borrowed by another
   business.

Businesses that pass are written to the list with the date their paid time runs out. The apps and
the website show only businesses on the list.

Environment (GitHub secrets and variables):
  CLOUDKIT_KEY_ID, CLOUDKIT_PRIVATE_KEY      CloudKit server-to-server key (PEM, prime256v1)
  CLOUDKIT_ENVIRONMENT                       development or production (default development)
  APPSTORE_KEY_ID, APPSTORE_ISSUER_ID,
  APPSTORE_PRIVATE_KEY                       App Store Connect In-App Purchase key (.p8 contents)

Exit codes: 0 = list written (or unchanged), 1 = couldn't check, previous list kept.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

CONTAINER = "iCloud.com.asheriogroupllc.LocalBusinesses"
BUNDLE_ID = "com.asheriogroupllc.LocalBusinesses.business"
PRODUCTS = {
    "com.asheriogroupllc.LocalBusinesses.business.monthly": "monthly",
    "com.asheriogroupllc.LocalBusinesses.business.yearly": "yearly",
}
# Must match AppConfig.accountTokenNamespace in Shared/AppConfig.swift (private repo 4x13/Local-Businesses).
ACCOUNT_TOKEN_NAMESPACE = "LocalBusinesses.account:"
# Apple statuses that mean the business has paid: 1 active, 4 billing grace period.
PAID_STATUSES = {1, 4}
# Extra time on top of Apple's expiry, so a renewal that lands between checks never hides a business.
GRACE_HOURS = 24

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "site" / "data" / "memberships.json"
# Our own demo businesses (for App Review), listed by the repo owner instead of paid through Apple.
DEMO = Path(__file__).resolve().parent / "demo-businesses.json"


# ---- Shared rules (tested in test_verify_memberships.py) ------------------------------------

def account_token(business_record_name: str) -> str:
    """The appAccountToken the business app passes at checkout for this business."""
    digest = bytearray(hashlib.sha256((ACCOUNT_TOKEN_NAMESPACE + business_record_name).encode()).digest()[:16])
    digest[6] = (digest[6] & 0x0F) | 0x50  # version 5 layout
    digest[8] = (digest[8] & 0x3F) | 0x80  # RFC 4122 variant
    return str(uuid.UUID(bytes=bytes(digest)))


def owner_matches(record_name: str, creator: str | None) -> bool:
    return bool(creator) and record_name == "business" + creator


def jws_payload(jws: str) -> dict:
    """Payload of a JWS that came straight from Apple's API over TLS."""
    part = jws.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def membership_from_status(record_name: str, status_response: dict) -> dict | None:
    """Returns {"activeUntil", "plan"} when Apple says this business has paid, else None."""
    if status_response.get("bundleId") != BUNDLE_ID:
        return None
    expected_token = account_token(record_name).lower()
    best = None
    for group in status_response.get("data", []):
        for item in group.get("lastTransactions", []):
            if item.get("status") not in PAID_STATUSES:
                continue
            tx = jws_payload(item["signedTransactionInfo"])
            if tx.get("bundleId") != BUNDLE_ID or tx.get("productId") not in PRODUCTS:
                continue
            if tx.get("revocationDate"):
                continue
            if (tx.get("appAccountToken") or "").lower() != expected_token:
                continue
            expires_ms = tx.get("expiresDate") or 0
            if item.get("signedRenewalInfo"):
                grace_ms = jws_payload(item["signedRenewalInfo"]).get("gracePeriodExpiresDate") or 0
                expires_ms = max(expires_ms, grace_ms)
            if best is None or expires_ms > best[0]:
                best = (expires_ms, PRODUCTS[tx["productId"]])
    if best is None:
        return None
    until = dt.datetime.fromtimestamp(best[0] / 1000, dt.timezone.utc) + dt.timedelta(hours=GRACE_HOURS)
    if until <= dt.datetime.now(dt.timezone.utc):
        return None
    return {"activeUntil": iso(until), "plan": best[1]}


def iso(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---- Signing -------------------------------------------------------------------------------

def _load_key(pem: str):
    from cryptography.hazmat.primitives import serialization
    return serialization.load_pem_private_key(pem.replace("\\n", "\n").encode(), password=None)


def _sign_der(key, message: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    return key.sign(message, ec.ECDSA(hashes.SHA256()))


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def app_store_jwt(key_id: str, issuer: str, pem: str) -> str:
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    header = {"alg": "ES256", "kid": key_id, "typ": "JWT"}
    now = int(time.time())
    payload = {"iss": issuer, "iat": now, "exp": now + 1200, "aud": "appstoreconnect-v1", "bid": BUNDLE_ID}
    signing_input = _b64url(json.dumps(header).encode()) + "." + _b64url(json.dumps(payload).encode())
    r, s = decode_dss_signature(_sign_der(_load_key(pem), signing_input.encode()))
    return signing_input + "." + _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


# ---- HTTP ----------------------------------------------------------------------------------

class HTTPError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status


def request(url: str, *, method: str = "GET", headers: dict | None = None, body: bytes | None = None) -> dict:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise HTTPError(error.code, error.read().decode(errors="replace")) from None


def cloudkit_businesses(key_id: str, pem: str, environment: str) -> list[dict]:
    """Every Business record: record name, creator and saved transaction ID."""
    key = _load_key(pem)
    subpath = f"/database/1/{CONTAINER}/{environment}/public/records/query"
    records, marker = [], None
    while True:
        query = {
            "query": {"recordType": "Business"},
            "resultsLimit": 200,
            "desiredKeys": ["storeTransactionID"],
        }
        if marker:
            query["continuationMarker"] = marker
        body = json.dumps(query).encode()
        date = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        body_hash = base64.b64encode(hashlib.sha256(body).digest()).decode()
        signature = base64.b64encode(_sign_der(key, f"{date}:{body_hash}:{subpath}".encode())).decode()
        result = request("https://api.apple-cloudkit.com" + subpath, method="POST", body=body, headers={
            "Content-Type": "application/json",
            "X-Apple-CloudKit-Request-KeyID": key_id,
            "X-Apple-CloudKit-Request-ISO8601Date": date,
            "X-Apple-CloudKit-Request-SignatureV1": signature,
        })
        for record in result.get("records", []):
            if record.get("serverErrorCode"):
                continue
            records.append({
                "recordName": record["recordName"],
                "creator": (record.get("created") or {}).get("userRecordName"),
                "transactionID": ((record.get("fields") or {}).get("storeTransactionID") or {}).get("value"),
            })
        marker = result.get("continuationMarker")
        if not marker:
            return records


def subscription_status(transaction_id: str, token: str) -> dict | None:
    """Apple's status for a transaction. Tries production first, then sandbox (TestFlight)."""
    for host in ("api.storekit.itunes.apple.com", "api.storekit-sandbox.itunes.apple.com"):
        try:
            return request(f"https://{host}/inApps/v1/subscriptions/{transaction_id}",
                           headers={"Authorization": f"Bearer {token}"})
        except HTTPError as error:
            # Production answers 401 until the app is released, so a TestFlight purchase
            # is only found in the sandbox. Move on to the sandbox in those cases.
            if error.status in (400, 404) or (error.status == 401 and "sandbox" not in host):
                continue
            raise
    return None


# ---- Main ----------------------------------------------------------------------------------

def demo_memberships(now: dt.datetime) -> dict:
    """Entries from demo-businesses.json whose activeUntil is still in the future."""
    try:
        listed = json.loads(DEMO.read_text()).get("businesses", {})
    except (OSError, ValueError):
        return {}
    return {name: entry for name, entry in listed.items()
            if dt.datetime.fromisoformat(entry["activeUntil"].replace("Z", "+00:00")) > now}


def load_previous() -> dict:
    try:
        return json.loads(OUTPUT.read_text())
    except (OSError, ValueError):
        return {"businesses": {}}


def main() -> int:
    env = os.environ
    required = ["CLOUDKIT_KEY_ID", "CLOUDKIT_PRIVATE_KEY", "APPSTORE_KEY_ID", "APPSTORE_ISSUER_ID", "APPSTORE_PRIVATE_KEY"]
    missing = [name for name in required if not env.get(name)]
    if missing:
        print("Membership check skipped. Missing secrets: " + ", ".join(missing))
        return 0

    environment = env.get("CLOUDKIT_ENVIRONMENT") or "development"
    previous = load_previous().get("businesses", {})
    now = dt.datetime.now(dt.timezone.utc)

    try:
        businesses = cloudkit_businesses(env["CLOUDKIT_KEY_ID"], env["CLOUDKIT_PRIVATE_KEY"], environment)
    except Exception as error:  # Keep the last good list rather than hiding everyone.
        print(f"Couldn't read businesses from CloudKit: {error}")
        return 1

    token = app_store_jwt(env["APPSTORE_KEY_ID"], env["APPSTORE_ISSUER_ID"], env["APPSTORE_PRIVATE_KEY"])
    active: dict[str, dict] = {}
    claimed: dict[str, str] = {}
    for business in businesses:
        name, tx_id = business["recordName"], business["transactionID"]
        if not owner_matches(name, business["creator"]) or not tx_id or not str(tx_id).isdigit():
            continue
        if tx_id in claimed:  # One subscription can't pay for two businesses.
            print(f"{name}: transaction already used by {claimed[tx_id]}")
            continue
        try:
            status = subscription_status(str(tx_id), token)
        except Exception as error:
            # Apple didn't answer for this one. Keep its last verified entry until that runs out.
            kept = previous.get(name)
            if kept and dt.datetime.fromisoformat(kept["activeUntil"].replace("Z", "+00:00")) > now:
                active[name] = kept
            print(f"{name}: couldn't check with Apple ({error})")
            continue
        membership = status and membership_from_status(name, status)
        if membership:
            active[name] = membership
            claimed[tx_id] = name

    for name, entry in demo_memberships(now).items():
        active.setdefault(name, entry)

    document = {
        "environment": environment,
        "businesses": dict(sorted(active.items())),
    }
    old = load_previous()
    if {k: old.get(k) for k in document} == document:
        print(f"No change: {len(active)} active of {len(businesses)} businesses.")
        return 0
    document = {"generatedAt": iso(now), **document}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(document, indent=2) + "\n")
    print(f"Updated: {len(active)} active of {len(businesses)} businesses.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
