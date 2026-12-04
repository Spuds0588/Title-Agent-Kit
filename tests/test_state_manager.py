"""Tests for scripts/state_manager.py — deterministic order state."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import state_manager as sm  # noqa: E402


class KeyingTests(unittest.TestCase):
    def test_order_id_wins(self):
        self.assertEqual(sm.order_key({"order_id": "2026-0417", "county": "Anoka"}), "2026-0417")

    def test_same_address_different_spelling_same_key(self):
        first = sm.order_key({"county": "Hennepin", "property_address": "350 5th Street North, Minneapolis"})
        second = sm.order_key({"county": "Hennepin", "property_address": "350 5TH ST N Minneapolis"})
        self.assertEqual(first, second)

    def test_county_changes_key(self):
        a = sm.order_key({"county": "Hennepin", "property_address": "350 5th St N"})
        b = sm.order_key({"county": "Ramsey", "property_address": "350 5th St N"})
        self.assertNotEqual(a, b)

    def test_unkeyed_order_still_deterministic(self):
        first = sm.order_key({})
        second = sm.order_key({})
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("unkeyed-"))

    def test_normalize_name_strips_entity_suffixes(self):
        self.assertEqual(sm.normalize_name("ACME HOLDINGS, LLC"), sm.normalize_name("Acme Holdings"))


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tak-test-")
        self.store = sm.OrderStore(self.tmp, os.path.join(self.tmp, "orders"))
        self.order = {
            "order_id": "T-100",
            "property_address": "1234 Main St, Anoka, MN 55303",
            "county": "Anoka",
            "parcel_ids": ["12-34-56-78-0001", "12-34-56-78-0002"],
            "sellers": [{"name": "Jane Q Seller", "type": "individual"}],
            "buyers": [{"name": "Acme Holdings LLC", "type": "entity"}],
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_init_creates_layout_and_is_idempotent(self):
        state, created = self.store.init(self.order)
        self.assertTrue(created)
        key = state["order_key"]
        for sub in ("01_intake", "02_public_checks", "runs", "logs"):
            self.assertTrue(os.path.isdir(os.path.join(self.store.order_dir(key), sub)), sub)
        again, created_again = self.store.init(self.order)
        self.assertFalse(created_again)
        self.assertEqual(again["order_key"], key)
        audit = os.path.join(self.store.order_dir(key), "logs", "audit.jsonl")
        with open(audit, encoding="utf-8") as handle:
            self.assertGreaterEqual(len(handle.readlines()), 2)

    def test_record_check_per_parcel(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.record_check(key, "county_tax", "ok", data={"total_tax": "$1.00"},
                                artifacts=["02_public_checks/x.png"], data_as_of="2026-12-04",
                                parcel_id="12-34-56-78-0001")
        self.store.record_check(key, "county_tax", "stuck", parcel_id="12-34-56-78-0002")
        reloaded = self.store.load(key)
        self.assertEqual(reloaded["checks"]["county_tax"]["12-34-56-78-0001"]["status"], "ok")
        self.assertEqual(reloaded["checks"]["county_tax"]["12-34-56-78-0002"]["status"], "stuck")
        status = self.store.status(key)
        self.assertEqual(status["county_tax"]["parcels_checked"], 2)
        self.assertEqual(status["county_tax"]["parcels_expected"], 2)

    def test_record_rejects_unknown_check(self):
        state, _ = self.store.init(self.order)
        with self.assertRaises(SystemExit):
            self.store.record_check(state["order_key"], "sales_tax", "ok")

    def test_flags_are_upserted(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.add_flag(key, "OWNER_MISMATCH", "owner differs", "high", "02_public_checks/x.png")
        self.store.add_flag(key, "OWNER_MISMATCH", "owner differs more", "critical", "02_public_checks/x.png")
        flags = self.store.load(key)["flags"]
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["severity"], "critical")
        self.store.clear_flag(key, "OWNER_MISMATCH")
        self.assertEqual(self.store.load(key)["flags"], [])

    def test_snapshot_then_diff_reports_changes(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.record_check(key, "county_tax", "ok", data={"total_tax": "$1.00"},
                                parcel_id="12-34-56-78-0001")
        run_id = self.store.snapshot(key)
        self.assertTrue(os.path.isdir(os.path.join(self.store.order_dir(key), "runs", run_id)))
        self.assertEqual(self.store.diff(key), [])

        self.store.record_check(key, "county_tax", "ok", data={"total_tax": "$2.50"},
                                parcel_id="12-34-56-78-0001")
        changes = self.store.diff(key)
        fields = {change["field"]: change for change in changes}
        target = "checks.county_tax.12-34-56-78-0001.data.total_tax"
        self.assertIn(target, fields)
        self.assertEqual(fields[target]["before"], "$1.00")
        self.assertEqual(fields[target]["after"], "$2.50")

    def test_diff_names_the_changed_record_in_a_list(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.snapshot(key)
        self.store.add_flag(key, "OWNER_MISMATCH", "seller differs", "high")
        paths = {change["field"] for change in self.store.diff(key)}
        self.assertIn("flags[0].code", paths)
        self.assertNotIn("flags", paths, "a record list should diff per item, not as one blob")

    def test_diff_ignores_volatile_timestamps(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.snapshot(key)
        self.store.add_flag(key, "X", "y", "low")
        paths = {change["field"] for change in self.store.diff(key)}
        self.assertNotIn("updated_utc", paths)
        self.assertNotIn("runs", paths)

    def test_followups_due(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.set_followup(key, "tax-delinquent", "2026-12-11", subject="Tax")
        due_later = self.store.due_followups("2026-12-10")
        self.assertEqual(due_later, [])
        due_now = self.store.due_followups("2026-12-12")
        self.assertEqual(len(due_now), 1)
        self.assertEqual(due_now[0]["order_key"], key)
        self.store.set_followup(key, "tax-delinquent", "2026-12-11", status="sent")
        self.assertEqual(self.store.due_followups("2026-12-12"), [])

    def test_summary_has_required_sections_and_disclaimer(self):
        state, _ = self.store.init(self.order)
        key = state["order_key"]
        self.store.record_check(key, "county_tax", "ok", data={"total_tax": "$1.00"},
                                artifacts=["02_public_checks/x.png"],
                                data_as_of="2026-12-04", parcel_id="12-34-56-78-0001")
        self.store.add_flag(key, "TAX_DELINQUENT", "prior year due", "high",
                            "02_public_checks/x.png", "https://example.gov")
        text = self.store.render_summary(key)
        for heading in ("## Changes Since Last Check", "## Cleared Checks",
                        "## Red Flags / Pre-Check Alerts", "## Saved Artifacts", "## Next Steps"):
            self.assertIn(heading, text)
        self.assertIn("AUTOMATED PRE-CHECK ONLY", text)
        self.assertIn("TAX_DELINQUENT", text)
        path = self.store.write_summary(key)
        self.assertTrue(os.path.isfile(path))

    def test_cli_init_and_status(self):
        order_path = os.path.join(self.tmp, "order.json")
        with open(order_path, "w", encoding="utf-8") as handle:
            json.dump(self.order, handle)
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "state_manager.py"),
             "--root", self.tmp, "init", "--order", order_path],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["order_key"], "t-100")
        self.assertTrue(payload["created"])

        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "state_manager.py"),
             "--root", self.tmp, "status", "--key", "t-100"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("county_tax", result.stdout)


if __name__ == "__main__":
    unittest.main()
