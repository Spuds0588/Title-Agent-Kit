"""Washington's Aumentum account page: labels in divs, payment history in a grid.

The first converted adapter navigated to a recorded Account.aspx deep link and
filled the landmark's address into it, and its extraction kept Anoka-style labels
the page does not print. These tests pin the repaired contract.
"""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))

import runner  # noqa: E402

PAYMENT_TABLE = {
    "head": [],
    "rows": [
        ["Tax Year", "Bill Number", "Date Paid", "Receipt Number", "Amount Paid"],
        ["2026", "3448203", "10/14/26", "B26.64552", "$2,031.00"],
        ["2026", "3448203", "5/14/26", "B26.29282", "$2,031.00"],
        ["2025", "3114953", "10/13/25", "B25.55218", "$1,910.00"],
    ],
}

LATEST_FIELDS = {
    "fields": {
        "tax_year": {"row": "latest", "cell": 0},
        "last_payment_date": {"row": "latest", "cell": 2},
        "last_payment_amount": {"row": "latest", "cell": 4},
    }
}


class LatestRowTests(unittest.TestCase):
    def test_the_newest_year_row_wins(self):
        found = runner.labeled_table([PAYMENT_TABLE], LATEST_FIELDS)
        self.assertEqual(found["tax_year"], "2026")
        self.assertEqual(found["last_payment_date"], "10/14/26")
        self.assertEqual(found["last_payment_amount"], "$2,031.00")

    def test_the_newest_year_is_chosen_by_value_not_row_order(self):
        rows = [["2025", "1", "10/13/25", "B25", "$1,910.00"],
                ["2026", "2", "10/14/26", "B26", "$2,031.00"]]
        found = runner.labeled_table([{"head": [], "rows": rows}], LATEST_FIELDS)
        self.assertEqual(found["tax_year"], "2026")
        self.assertEqual(found["last_payment_amount"], "$2,031.00")

    def test_a_statement_document_row_is_not_a_year_row(self):
        # The statements table above the payment grid has cells like
        # "2026 TAX STATEMENT"; only a bare year is a payment year.
        statements = {"head": [], "rows": [
            ["Tax Year 2026", "Tax Year 2025"],
            ["2026 TAX STATEMENT", "2025 TAX STATEMENT"]]}
        found = runner.labeled_table([statements, PAYMENT_TABLE], LATEST_FIELDS)
        self.assertEqual(found["tax_year"], "2026")
        self.assertEqual(found["last_payment_date"], "10/14/26")

    def test_a_table_without_year_rows_contributes_nothing(self):
        found = runner.labeled_table([{"head": [], "rows": [["Owner", "LOCK"]]}],
                                     {"fields": {"tax_year": {"row": "latest", "cell": 0}}})
        self.assertEqual(found, {})


class FakeChrome:
    """Just enough of the CDP page for extract_with_js."""

    def __init__(self, text, tables):
        self.text = text
        self.tables = tables

    def body_text(self):
        return self.text

    def evaluate(self, expression, await_promise=True):
        if "querySelectorAll('table')" in expression:
            return self.tables
        return None


class LabeledLinesPlusTablesTests(unittest.TestCase):
    TEXT = ("Account Information\nOwner of Record:\nLOCK STERLING & BETH DOHERTY\n"
            "Mailing Address:\n314 STILLWATER AVE W STILLWATER MN 55082\n"
            "Parcel Number:\n21.030.20.34.0083\n"
            "Property Address:\n314 STILLWATER AVE W STILLWATER MN\n"
            "Taxing District:\n7601 STILLWATER U-834-MSCWMO\n"
            "Payment History (Select to Expand)\n")

    def test_labels_and_the_payment_grid_are_read_together(self):
        spec = {"strategy": "labeled_lines",
                "labels": {"parcel_id": "Parcel Number", "owner_name": "Owner of Record",
                           "property_address": "Property Address",
                           "owner_address": "Mailing Address",
                           "taxing_district": "Taxing District"},
                "tables": LATEST_FIELDS}
        found = runner.extract_with_js(FakeChrome(self.TEXT, [PAYMENT_TABLE]), spec)
        self.assertEqual(found["parcel_id"], "21.030.20.34.0083")
        self.assertEqual(found["owner_name"], "LOCK STERLING & BETH DOHERTY")
        self.assertEqual(found["property_address"], "314 STILLWATER AVE W STILLWATER MN")
        self.assertEqual(found["taxing_district"], "7601 STILLWATER U-834-MSCWMO")
        self.assertEqual(found["last_payment_amount"], "$2,031.00")

    def test_a_missing_label_stays_null(self):
        found = runner.extract_with_js(FakeChrome("Parcel Number:\n21.030.20.34.0083\n",
                                                  [PAYMENT_TABLE]),
                                       {"strategy": "labeled_lines",
                                        "labels": {"parcel_id": "Parcel Number",
                                                   "owner_name": "Owner of Record"}})
        self.assertEqual(found["parcel_id"], "21.030.20.34.0083")
        self.assertIsNone(found["owner_name"])


class WashingtonAdapterTests(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "packs", "mn", "rpa", "adapters", "washington_tax.json"),
                  "r", encoding="utf-8") as handle:
            self.adapter = json.load(handle)

    def test_it_searches_from_the_public_start_url_with_the_requested_pin(self):
        self.assertEqual(self.adapter["start_url"], "https://mn-washington.publicaccessnow.com/")
        navigations = [step.get("url") for step in self.adapter["steps"]
                       if step.get("action") == "navigate"]
        self.assertEqual(navigations, ["https://mn-washington.publicaccessnow.com/"])
        # The recorded deep link carried a session id and the landmark parcel.
        self.assertNotIn("Account.aspx", json.dumps(navigations))
        pins = [step.get("value") for step in self.adapter["steps"] if step.get("action") == "type"]
        self.assertEqual(pins, ["{{parcel_id}}"])

    def test_no_recorded_landmark_value_is_baked_into_the_recipe(self):
        rendered = json.dumps({k: self.adapter[k] for k in ("steps", "extract")})
        self.assertNotIn("21.030.20.34.0083", rendered)
        self.assertNotIn("314", rendered)
        self.assertNotIn("stillwater", rendered.lower())

    def test_extraction_reads_the_labels_the_account_page_prints(self):
        labels = self.adapter["extract"]["labels"]
        self.assertEqual(labels["parcel_id"], "Parcel Number")
        self.assertEqual(labels["owner_name"], "Owner of Record")
        self.assertEqual(labels["owner_address"], "Mailing Address")
        self.assertNotIn("total_tax", labels, "this page shows paid installments, not tax due")
        self.assertEqual(self.adapter["extract"]["tables"]["fields"]["tax_year"]["row"], "latest")


if __name__ == "__main__":
    unittest.main()
