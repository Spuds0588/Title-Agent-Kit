"""Pure-function tests for the live adapter verifier.

The verifier shells out to a browser for the live part, but everything that
decides pass/fail, Stuck, and "the page moved, refresh the baseline" is plain
logic. That logic was previously only exercised by running against real
government portals, which meant it was effectively untested.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import verify_live_adapters as v  # noqa: E402


def expectation(field, match="equals", value="", required=True):
    item = {"field": field, "match": match, "required": required}
    if value != "":
        item["value"] = value
    return item


class CompareTests(unittest.TestCase):
    def test_equals_ignores_case_and_whitespace(self):
        ok, message = v.compare(expectation("status", value="Active"), "  active ")
        self.assertTrue(ok, message)

    def test_missing_value_never_passes(self):
        for mode in ("equals", "contains", "money", "digits", "regex"):
            ok, _ = v.compare(expectation("field", mode, "x"), None)
            self.assertFalse(ok, mode)

    def test_money_normalizes_dollars_and_commas(self):
        ok, message = v.compare(expectation("total", "money", "1234.5"), "$1,234.50 due")
        self.assertTrue(ok, message)
        ok, _ = v.compare(expectation("total", "money", "18.27"), "$18.28")
        self.assertFalse(ok)

    def test_money_any_accepts_any_amount(self):
        ok, _ = v.compare(expectation("row", "money_any"), "Total Due $1.46 $0.06 $1.52")
        self.assertTrue(ok)
        ok, _ = v.compare(expectation("row", "money_any"), "no amounts here")
        self.assertFalse(ok)

    def test_digits_ignores_delimiters(self):
        ok, message = v.compare(
            expectation("parcel", "digits", "2202924420128"), "22-029-24-42-0128")
        self.assertTrue(ok, message)

    def test_contains_is_case_insensitive(self):
        ok, _ = v.compare(
            expectation("owner", "contains", "bit nlg"), "BIT NLG III INVESTORS LLC")
        self.assertTrue(ok)

    def test_absent_requires_an_empty_field(self):
        ok, _ = v.compare(expectation("assessments", "absent"), None)
        self.assertTrue(ok)
        ok, message = v.compare(expectation("assessments", "absent"), "Solid waste fee:")
        self.assertFalse(ok)
        self.assertIn("unexpectedly present", message)

    def test_regex_mode(self):
        ok, _ = v.compare(expectation("x", "regex", r"^Active"), "Active / In Good Standing")
        self.assertTrue(ok)

    def test_unknown_mode_fails_loudly(self):
        ok, message = v.compare(expectation("x", "nonsense", "y"), "y")
        self.assertFalse(ok)
        self.assertIn("unknown match mode", message)


class BlockDetectionTests(unittest.TestCase):
    def test_detects_maintenance_and_captcha(self):
        self.assertEqual(v.detect_block("The System is currently unavailable due to maintenance"),
                         "unavailable due to maintenance")
        self.assertIsNotNone(v.detect_block("Please complete the CAPTCHA"))
        self.assertIsNone(v.detect_block("Owner name: ACME"))

    def test_detects_a_refused_connection_not_as_a_missing_selector(self):
        page = "This site can’t be reached\nThe connection was reset.\nERR_CONNECTION_RESET"
        self.assertEqual(v.detect_network_error(page), "ERR_CONNECTION_RESET")
        self.assertIsNone(v.detect_network_error("Owner name: ACME"))


class BaselineSuggestionTests(unittest.TestCase):
    def test_suggests_only_the_failed_expectations(self):
        check = {"expect": [expectation("owner", "contains", "X"),
                            expectation("total", "money", "18.27"),
                            expectation("status", value="Active")]}
        fields = {"owner": "BIT NLG III INVESTORS LLC", "total": "$19.79",
                  "status": "Active"}
        comparisons = [{"field": "owner", "ok": True},
                       {"field": "total", "ok": False},
                       {"field": "status", "ok": True}]
        suggestion = v.baseline_suggestion(check, fields, comparisons)
        self.assertEqual(suggestion, [{"field": "total", "match": "money", "value": "$19.79"}])

    def test_suggestion_value_is_bounded(self):
        check = {"expect": [expectation("blob", value="x")]}
        fields = {"blob": "y" * 400}
        suggestion = v.baseline_suggestion(check, fields, [{"field": "blob", "ok": False}])
        self.assertEqual(len(suggestion[0]["value"]), 120)

    def test_no_failures_means_no_suggestion(self):
        check = {"expect": [expectation("a", value="b")]}
        self.assertEqual(v.baseline_suggestion(check, {"a": "b"}, [{"field": "a", "ok": True}]), [])


class CommittedBaselineTests(unittest.TestCase):
    """Invariants the committed baselines must keep."""

    def setUp(self):
        self.checks = v.load_checks()

    def test_ids_are_unique_and_every_adapter_exists(self):
        ids = [check["id"] for check in self.checks]
        self.assertEqual(len(ids), len(set(ids)))
        for check in self.checks:
            path = os.path.join(v.RPA_DIR, "adapters", f"{check['adapter']}.json")
            self.assertTrue(os.path.isfile(path), path)

    def test_a_baseline_only_contacts_a_county_that_has_a_recording(self):
        # `recipe_unverified` means "no recorded session yet". A site that has one
        # (recorded or automated) is exactly what the verifier is for.
        forbidden = v.unverified_counties()
        recorded = v.recorded_adapters()
        # Scott has a recording now, so its baseline may read the portal; a county
        # with no recorded session must never be queried.
        self.assertNotIn("scott", forbidden)
        self.assertIn("scott_tax", recorded)
        for check in self.checks:
            county = (check.get("county") or "").lower()
            if county in forbidden:
                self.assertIn(check["adapter"], recorded,
                              f"{check['id']} would query a county with no recording")

    def test_ramsey_counts_as_recorded_so_its_baseline_can_run(self):
        self.assertIn("ramsey_tax", v.recorded_adapters())
        self.assertIn("ramsey_tax", [check["id"] for check in self.checks])

    def test_every_check_asserts_something_and_has_args(self):
        for check in self.checks:
            self.assertTrue(check.get("expect"), check["id"])
            self.assertTrue(check.get("args"), check["id"])
            self.assertTrue(check.get("landmark"), check["id"])


if __name__ == "__main__":
    unittest.main()
