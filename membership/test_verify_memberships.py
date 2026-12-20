"""Tests for the membership rules. Run: python3 -m unittest discover -s membership -v"""

import base64
import datetime as dt
import json
import unittest

import verify_memberships as vm

RECORD = "business_4f1c0b2e9a8d7c6b5a4f3e2d1c0b9a8f"
CREATOR = "_4f1c0b2e9a8d7c6b5a4f3e2d1c0b9a8f"
DAY_MS = 86_400_000


def jws(payload: dict) -> str:
    encode = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{encode({'alg': 'ES256'})}.{encode(payload)}.sig"


def status(*, status=1, product="com.asheriogroupllc.LocalBusinesses.business.monthly",
           token=None, expires_in_days=20, bundle=vm.BUNDLE_ID, revoked=False):
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    tx = {
        "bundleId": bundle,
        "productId": product,
        "appAccountToken": token if token is not None else vm.account_token(RECORD),
        "expiresDate": now_ms + expires_in_days * DAY_MS,
    }
    if revoked:
        tx["revocationDate"] = now_ms
    return {
        "bundleId": bundle,
        "data": [{"lastTransactions": [{"status": status, "signedTransactionInfo": jws(tx)}]}],
    }


class MembershipRules(unittest.TestCase):
    def test_token_matches_swift(self):
        # Same value as AppConfig.accountToken(forBusiness:) in Shared/AppConfig.swift.
        self.assertEqual(vm.account_token("business_abc"), "a7901afa-87bd-53f4-b8cb-976cc5191cda")

    def test_paid_business_is_active(self):
        result = vm.membership_from_status(RECORD, status())
        self.assertIsNotNone(result)
        self.assertEqual(result["plan"], "monthly")

    def test_yearly_plan(self):
        result = vm.membership_from_status(RECORD, status(product="com.asheriogroupllc.LocalBusinesses.business.yearly"))
        self.assertEqual(result["plan"], "yearly")

    def test_grace_period_counts_as_paid(self):
        self.assertIsNotNone(vm.membership_from_status(RECORD, status(status=4)))

    def test_expired_billing_retry_and_revoked_are_not_paid(self):
        for s in (2, 3, 5):
            self.assertIsNone(vm.membership_from_status(RECORD, status(status=s)), s)
        self.assertIsNone(vm.membership_from_status(RECORD, status(revoked=True)))

    def test_someone_elses_receipt_is_rejected(self):
        other = vm.account_token("business_someoneelse")
        self.assertIsNone(vm.membership_from_status(RECORD, status(token=other)))
        self.assertIsNone(vm.membership_from_status(RECORD, status(token="")))

    def test_other_app_or_product_is_rejected(self):
        self.assertIsNone(vm.membership_from_status(RECORD, status(bundle="com.example.other")))
        self.assertIsNone(vm.membership_from_status(RECORD, status(product="com.example.coins")))

    def test_long_expired_is_rejected(self):
        self.assertIsNone(vm.membership_from_status(RECORD, status(expires_in_days=-3)))

    def test_owner_must_match_record(self):
        self.assertTrue(vm.owner_matches(RECORD, CREATOR))
        self.assertFalse(vm.owner_matches(RECORD, "_someoneelse"))
        self.assertFalse(vm.owner_matches(RECORD, None))


class AppleLookup(unittest.TestCase):
    def test_unreleased_app_falls_back_to_sandbox(self):
        calls = []
        def fake(url, headers=None, **_):
            calls.append(url)
            if "sandbox" in url:
                return {"bundleId": vm.BUNDLE_ID, "data": []}
            raise vm.HTTPError(401, "")
        original, vm.request = vm.request, fake
        try:
            self.assertEqual(vm.subscription_status("123", "token"), {"bundleId": vm.BUNDLE_ID, "data": []})
        finally:
            vm.request = original
        self.assertEqual(len(calls), 2)

    def test_sandbox_401_is_an_error(self):
        def fake(url, headers=None, **_):
            raise vm.HTTPError(401, "")
        original, vm.request = vm.request, fake
        try:
            with self.assertRaises(vm.HTTPError):
                vm.subscription_status("123", "token")
        finally:
            vm.request = original


class DemoBusinesses(unittest.TestCase):
    def test_future_demo_entries_are_kept_and_past_ones_dropped(self):
        import tempfile, pathlib
        f = pathlib.Path(tempfile.mkdtemp()) / "demo.json"
        f.write_text(json.dumps({"businesses": {
            "business_a": {"activeUntil": "2999-01-01T00:00:00Z", "plan": "demo"},
            "business_b": {"activeUntil": "2000-01-01T00:00:00Z", "plan": "demo"}}}))
        original, vm.DEMO = vm.DEMO, f
        try:
            self.assertEqual(list(vm.demo_memberships(dt.datetime.now(dt.timezone.utc))), ["business_a"])
        finally:
            vm.DEMO = original


if __name__ == "__main__":
    unittest.main()
