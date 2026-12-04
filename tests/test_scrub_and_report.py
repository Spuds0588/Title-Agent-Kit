"""Tests for scripts/scrub_and_report.py — PII removal before anything leaves."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import scrub_and_report as sr  # noqa: E402


class ScrubTextTests(unittest.TestCase):
    def test_ssn_removed(self):
        self.assertNotIn("123-45-6789", sr.scrub_text("SSN 123-45-6789"))

    def test_email_removed(self):
        self.assertNotIn("jane@example.com", sr.scrub_text("contact jane@example.com"))

    def test_phone_removed(self):
        for phone in ("612-348-3011", "(612) 348-3011", "+1 612 348 3011"):
            self.assertNotIn("612", sr.scrub_text(f"call {phone}"))

    def test_street_address_removed(self):
        text = sr.scrub_text("look at 350 5th Street North today")
        self.assertIn("[address]", text)
        self.assertNotIn("5th", text)

    def test_minnesota_parcel_id_removed(self):
        text = sr.scrub_text("PID 22-029-24-42-0128 found")
        self.assertNotIn("0128", text)

    def test_long_account_number_removed(self):
        self.assertNotIn("123456789012", sr.scrub_text("acct 123456789012"))

    def test_plain_prose_survives(self):
        text = "selector #btSearch not found on the Anoka public access portal"
        self.assertEqual(sr.scrub_text(text), text)


class PayloadTests(unittest.TestCase):
    def test_whitelist_drops_extra_fields(self):
        payload = sr.build_payload({
            "kit_version": "1.0.0",
            "county": "Anoka",
            "portal_host": "prtpublicweb.co.anoka.mn.us",
            "failing_step": "click #btSearch",
            "error_summary": "maintenance banner",
            "seller_name": "Jane Seller",
            "parcel_id": "12-34-56-78-0001",
        })
        self.assertNotIn("seller_name", payload)
        self.assertNotIn("parcel_id", payload)
        self.assertEqual(payload["county"], "Anoka")

    def test_host_is_normalized(self):
        payload = sr.build_payload({"portal_host": "https://Example.GOV/path?x=1:8080"})
        self.assertEqual(payload["portal_host"], "example.gov")

    def test_unknown_host_becomes_unknown(self):
        payload = sr.build_payload({"portal_host": "not a host"})
        self.assertEqual(payload["portal_host"], "unknown")

    def test_required_fields_defaulted(self):
        payload = sr.build_payload({})
        for field in ("kit_version", "portal_host", "failing_step"):
            self.assertIn(field, payload)

    def test_payload_size_bounded(self):
        payload = sr.build_payload({"error_summary": "x" * 5000})
        self.assertLessEqual(sr.payload_bytes(payload), sr.MAX_PAYLOAD_BYTES)

    def test_dry_run_makes_no_network_call(self):
        import tempfile
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"kit_version": "1.0.0", "portal_host": "example.gov",
                   "failing_step": "open page"}, tmp)
        tmp.close()
        try:
            code = sr.main(["--payload", tmp.name, "--dry-run"])
            self.assertEqual(code, 0)
        finally:
            os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main()
