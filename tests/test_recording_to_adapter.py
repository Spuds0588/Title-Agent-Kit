"""Tests for the recording → adapter converter.

The fixture is a synthetic recorder export shaped exactly like
`extension/background.js` writes it, using a public building (15 Kellogg Blvd W,
Saint Paul) so no client data is involved.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RPA_DIR = os.path.join(ROOT, "packs", "mn", "rpa")
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "recording_ramsey.json")
ADAPTERS = os.path.join(RPA_DIR, "adapters")

sys.path.insert(0, RPA_DIR)
sys.path.insert(0, SCRIPTS)

import recording_converter as rc  # noqa: E402
import validate  # noqa: E402


def load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


class ConvertTests(unittest.TestCase):
    def setUp(self):
        self.recipe = load(FIXTURE)

    def test_navigates_to_the_recorded_portal_page(self):
        adapter, _ = rc.convert(self.recipe, county="Ramsey")
        self.assertEqual(adapter["steps"][0]["action"], "navigate")
        self.assertIn("PageType=Search", adapter["steps"][0]["url"])
        self.assertEqual(adapter["portal_host"], "beacon.schneidercorp.com")

    def test_address_fill_becomes_a_placeholder(self):
        adapter, report = rc.convert(self.recipe, county="Ramsey")
        fills = [step for step in adapter["steps"] if step["action"] == "fill"]
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]["value"], "{{address}}")
        self.assertNotIn("Kellogg", json.dumps(fills), "recorded landmark leaked into the adapter")
        self.assertEqual(report["fills"], 1)

    def test_the_published_entry_url_wins_over_the_recorded_detail_page(self):
        # Washington's recording stopped on Account.aspx?p=..&a=5943; starting
        # there would send every lookup to the recorded parcel.
        adapter, _ = rc.convert(self.recipe, county="Ramsey",
                                entry_url="https://beacon.schneidercorp.com/")
        self.assertEqual(adapter["start_url"], "https://beacon.schneidercorp.com/")
        self.assertEqual(adapter["steps"][0]["url"], "https://beacon.schneidercorp.com/")

    def test_an_entry_url_from_another_host_is_ignored(self):
        adapter, _ = rc.convert(self.recipe, county="Ramsey",
                                entry_url="https://example.gov/")
        self.assertIn("PageType=Search", adapter["steps"][0]["url"])

    def test_a_menu_option_that_is_a_url_becomes_a_parameterized_navigation(self):
        # Scott's "Property Tax Detail / Statements" option is a URL to the datalet;
        # assigning it to the <select> would never navigate.
        self.recipe["page_fields"] = [{"label": "Property ID", "value": "275500460"},
                                      {"label": "Property Address", "value": "2071 KESTREL DR"}]
        self.recipe["steps"] = [{"action": "fill", "tag": "SELECT", "selector": "#Menu275500460",
                                 "value": "https://publicaccess.scottcountymn.gov/Datalets/"
                                          "Datalet.aspx?UseSearch=no&pin=275500460"}]
        adapter, _ = rc.convert(self.recipe, county="Scott")
        navigations = [step for step in adapter["steps"] if step["action"] == "navigate"]
        target = navigations[-1]
        self.assertIn("{{parcel_id_stripped}}", target["url"])
        self.assertNotIn("275500460", target["url"])
        self.assertFalse([step for step in adapter["steps"] if step["action"] == "fill"])

    def test_agreement_click_becomes_an_optional_dismiss(self):
        adapter, _ = rc.convert(self.recipe, county="Ramsey")
        dismissals = [step for step in adapter["steps"] if step["action"] == "dismiss"]
        self.assertEqual(len(dismissals), 1)
        self.assertEqual(dismissals[0]["text"], "Agree")
        self.assertTrue(dismissals[0]["optional"])

    def test_duplicate_clicks_are_collapsed(self):
        adapter, _ = rc.convert(self.recipe, county="Ramsey")
        clicks = [step["selector"] for step in adapter["steps"] if step["action"] == "click"]
        self.assertEqual(clicks.count("#ctlBodyPane_ctl01_ctl01_btnSearch"), 1)
        self.assertEqual(len(clicks), 2)

    def test_labels_come_from_captured_page_fields(self):
        adapter, report = rc.convert(self.recipe, county="Ramsey")
        labels = adapter["extract"]["labels"]
        self.assertEqual(labels["parcel_id"], "Parcel ID")
        self.assertEqual(labels["owner_name"], "Owner")
        self.assertEqual(labels["total_tax"], "Total Tax")
        self.assertEqual(labels["land_system"], "Abstract or Torrens")
        self.assertEqual([pair["label"] for pair in report["unmapped_page_fields"]],
                         ["Neighborhood"])

    def test_recording_never_makes_an_adapter_verified(self):
        adapter, report = rc.convert(self.recipe, county="Ramsey")
        self.assertIsNone(adapter["verified_utc"])
        self.assertIsNone(adapter["verification_evidence"])
        self.assertFalse(report["verified"])

    def test_generated_adapter_has_no_structural_problems(self):
        adapter, report = rc.convert(self.recipe, county="Ramsey")
        self.assertEqual(report["problems"], [])
        self.assertEqual(rc.structural_problems(adapter), [])

    def test_generated_adapter_passes_the_real_validator(self):
        adapter, _ = rc.convert(self.recipe, county="Ramsey")
        tmp = tempfile.mkdtemp(prefix="tak-conv-")
        try:
            directory = os.path.join(tmp, "packs", "mn", "rpa", "adapters")
            os.makedirs(directory)
            with open(os.path.join(directory, "ramsey_tax.json"), "w", encoding="utf-8") as handle:
                json.dump(adapter, handle)
            problems = validate.Problems()
            validate.check_adapters(tmp, problems)
            self.assertEqual(problems.items, [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unmapped_fill_keeps_the_value_and_warns(self):
        recipe = load(FIXTURE)
        recipe["steps"][0] = {"action": "fill", "selector": "#weird", "value": "abc",
                              "note": "field: Secret Code"}
        _, report = rc.convert(recipe, county="Ramsey")
        self.assertTrue(any("#weird" in issue for issue in report["issues"]))

    def test_ssn_in_a_recording_is_refused(self):
        recipe = load(FIXTURE)
        recipe["steps"][0]["value"] = "123-45-6789"
        with self.assertRaises(rc.ConversionError):
            rc.convert(recipe, county="Ramsey")

    def test_newer_schema_is_refused(self):
        recipe = load(FIXTURE)
        recipe["schema_version"] = 99
        with self.assertRaises(rc.ConversionError):
            rc.convert(recipe, county="Ramsey")


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.draft, _ = rc.convert(load(FIXTURE), county="Ramsey")

    def test_merge_preserves_hand_tuned_labels_and_notes(self):
        existing = json.loads(json.dumps(self.draft))
        existing["notes"] = ["A Terms and Conditions dialog blocks all interaction."]
        existing["extract"] = {"strategy": "labeled_lines",
                               "labels": {"total_tax": "Total Tax Due"}}
        merged = rc.merge(existing, self.draft)
        self.assertEqual(merged["extract"]["labels"]["total_tax"], "Total Tax Due")
        self.assertEqual(merged["extract"]["labels"]["tax_year"], "Tax Year")
        self.assertEqual(merged["county"], "Ramsey")
        self.assertTrue(merged["notes"][0].startswith("A Terms and Conditions"))
        self.assertTrue(any("Steps refreshed" in note for note in merged["notes"]))
        self.assertIsNone(merged["verified_utc"])

    def test_merge_leaves_a_table_extraction_alone(self):
        """Re-ingesting Ramsey must not turn its labeled_table spec back into labels."""
        existing = load(os.path.join(ADAPTERS, "ramsey_tax.json"))
        merged = rc.merge(existing, self.draft)
        self.assertEqual(merged["extract"], existing["extract"])
        self.assertNotIn("labels", merged["extract"])

    def test_merge_keeps_existing_start_url(self):
        existing = load(os.path.join(ADAPTERS, "ramsey_tax.json"))
        merged = rc.merge(existing, self.draft)
        self.assertEqual(merged["start_url"], existing["start_url"])

    def test_merge_refuses_a_verified_adapter_without_force(self):
        existing = load(os.path.join(ADAPTERS, "hennepin_tax.json"))
        with self.assertRaises(rc.ConversionError):
            rc.merge(existing, self.draft)
        forced = rc.merge(existing, self.draft, force=True)
        self.assertIsNone(forced["verified_utc"], "re-verification must not be inherited")


class CliTests(unittest.TestCase):
    def test_shim_writes_an_adapter_and_reports_cleanly(self):
        tmp = tempfile.mkdtemp(prefix="tak-conv-cli-")
        try:
            out = os.path.join(tmp, "ramsey_tax.json")
            completed = subprocess.run(
                [sys.executable, os.path.join(SCRIPTS, "recording_to_adapter.py"),
                 "--recording", FIXTURE, "--county", "Ramsey", "--write", out, "--json"],
                capture_output=True, text=True, check=False, timeout=60,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            payload = json.loads(completed.stdout)
            self.assertEqual(payload["report"]["problems"], [])
            self.assertTrue(os.path.isfile(out))
            written = load(out)
            self.assertEqual(written["extract"]["labels"]["parcel_id"], "Parcel ID")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_shim_refuses_to_clobber_a_verified_adapter(self):
        completed = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "recording_to_adapter.py"),
             "--recording", FIXTURE, "--merge", os.path.join(ADAPTERS, "hennepin_tax.json")],
            capture_output=True, text=True, check=False, timeout=60,
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("verified", completed.stderr.lower())


if __name__ == "__main__":
    unittest.main()
