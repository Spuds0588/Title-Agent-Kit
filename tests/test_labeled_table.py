"""The table extractor that reads Beacon's parcel panel and tax grid.

Ramsey's live page (checked 2026-12-05) does not print `Owner: Ramsey County` as
text: the owner sits in the second cell of a `th Owner` row, and the tax figures
live in a year-column grid (`2026 Payable` newest-first). The old
`labeled_lines` extractor therefore returned the owner plus its address on one
line and could not see tax totals at all. These tests pin the replacement
against the exact shapes the live page returns, including the `+`/`=` decorator
column and the payer history table that also starts each row with a year.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))

import runner  # noqa: E402


def parcel_panel():
    return {"head": [], "rows": [
        ["Parcel ID", "062822130220"],
        ["Parcel Status", "Active"],
        ["Property Address", "15 KELLOGG BLVD W\nST PAUL MN 55102-1635"],
        ["Tax Classification", "5E CHARITABLE INSTITUTION;"],
        ["Owner", "Ramsey County", "121 7th Pl E Ste 2200\nSaint Paul MN 55101-2146"],
    ]}


def tax_grid():
    return {"head": [[], [], "2026 Payable", "2025 Payable", "2024 Payable", "2023 Payable", "2022 Payable"], "rows": [
        ["", "", "2026 Payable", "2025 Payable", "2024 Payable", "2023 Payable", "2022 Payable"],
        ["", "Estimated Market Value", "$39,747,200", "$39,747,200", "$41,227,300", "$35,849,800", "$34,142,700"],
        ["", "Taxable Market Value", "$0", "$0", "$0", "$0", "$0"],
        ["", "Special Assessments", "$41,205.88", "$40,011.42", "$53,987.68", "$38,925.34", "$36,722.01"],
        ["", "Total Taxes", "$41,205.88", "$40,011.42", "$53,987.68", "$38,925.34", "$36,722.01"],
        ["", "Outstanding Balance", "$0.00", "$0.00", "$0.00", "$0.00", "$0.00"],
    ]}


def payment_history():
    """Every row starts with a tax year, so a naive 'years mean header' read here
    would take 'Business Date' as a column header."""
    return {"head": [], "rows": [
        ["Tax Year", "Business Date", "Effective Date", "Transaction Type", "Tax Amount"],
        ["2026", "5/1/2026", "5/1/2026", "Payment", "$0.00"],
        ["2026", "2/26/2026", "2/26/2026", "Original", "$0.00"],
    ]}


SPEC = {
    "fields": {
        "parcel_id": {"row": "Parcel ID", "cell": 1},
        "property_address": {"row": "Property Address", "cell": 1},
        "owner_name": {"row": "Owner", "cell": 1},
        "tax_year": {"row": "Total Taxes", "column": "latest", "header": True, "normalize": "year"},
        "total_tax": {"row": "Total Taxes", "column": "latest"},
        "assessed_value": {"row": "Estimated Market Value", "column": "latest"},
    }
}


class TableExtractionTests(unittest.TestCase):
    def extract(self, tables=None, spec=None):
        return runner.labeled_table(tables or [parcel_panel(), tax_grid(), payment_history()],
                                    spec or SPEC)

    def test_reads_the_parcel_panel_cells(self):
        fields = self.extract()
        self.assertEqual(fields["parcel_id"], "062822130220")
        self.assertEqual(fields["property_address"], "15 KELLOGG BLVD W ST PAUL MN 55102-1635")

    def test_owner_is_the_name_not_the_name_plus_mailing_address(self):
        self.assertEqual(self.extract()["owner_name"], "Ramsey County")

    def test_tax_figures_come_from_the_newest_year_column(self):
        fields = self.extract()
        self.assertEqual(fields["total_tax"], "$41,205.88")
        self.assertEqual(fields["assessed_value"], "$39,747,200")

    def test_tax_year_is_normalized_out_of_the_column_header(self):
        self.assertEqual(self.extract()["tax_year"], "2026")

    def test_a_missing_row_is_absent_rather_than_guessed(self):
        spec = {"fields": {"land_system": {"row": "Land System", "cell": 1}}}
        self.assertEqual(self.extract(spec=spec), {})

    def test_a_row_with_a_decorator_cell_still_matches(self):
        table = {"head": [], "rows": [["", "", "2026 Payable", "2025 Payable"],
                                       ["=", "Total Taxes", "$10.00", "$9.00"]]}
        spec = {"fields": {"total_tax": {"row": "Total Taxes", "column": "latest"}}}
        fields = runner.labeled_table([table], spec)
        self.assertEqual(fields["total_tax"], "$10.00")

    def test_the_payment_history_years_are_not_mistaken_for_a_header(self):
        spec = {"fields": {"total_tax": {"row": "Payment", "column": "latest"}}}
        self.assertEqual(runner.labeled_table([payment_history()], spec), {})

    def test_year_header_in_the_table_head_is_used(self):
        table = {"head": [["", "", "2027 Payable", "2026 Payable"]],
                 "rows": [["", "Total Taxes", "$50.00", "$40.00"]]}
        spec = {"fields": {"total_tax": {"row": "Total Taxes", "column": "latest"}}}
        self.assertEqual(runner.labeled_table([table], spec)["total_tax"], "$50.00")

    def test_runs_with_no_tables_return_nothing(self):
        self.assertEqual(runner.labeled_table([], SPEC), {})
        self.assertEqual(runner.labeled_table(None, SPEC), {})


class RamseyAdapterTests(unittest.TestCase):
    """The shipped adapter and its baseline must describe the same fields."""

    def setUp(self):
        import json
        with open(os.path.join(ROOT, "packs", "mn", "rpa", "adapters", "ramsey_tax.json"),
                  encoding="utf-8") as handle:
            self.adapter = json.load(handle)
        with open(os.path.join(ROOT, "packs", "mn", "rpa", "live_checks.json"),
                  encoding="utf-8") as handle:
            checks = json.load(handle)["checks"]
        self.check = next(check for check in checks if check["id"] == "ramsey_tax")

    def test_it_reads_tables_rather_than_page_text(self):
        self.assertEqual(self.adapter["extract"]["strategy"], "labeled_table")
        self.assertNotIn("labels", self.adapter["extract"])

    def test_every_extracted_field_has_a_live_expectation(self):
        extracted = set(self.adapter["extract"]["fields"])
        expected = {item["field"] for item in self.check["expect"]}
        self.assertEqual(extracted, expected)

    def test_land_system_is_documented_as_intentionally_dropped(self):
        self.assertNotIn("land_system", self.adapter["extract"]["fields"])
        notes = " ".join(self.adapter["notes"])
        self.assertIn("land_system is intentionally NOT extracted", notes)

    def test_the_steps_are_the_recorded_ones(self):
        actions = [step["action"] for step in self.adapter["steps"]]
        self.assertEqual(actions, ["navigate", "dismiss", "fill", "click", "waitFor",
                                   "clickFirst", "waitFor", "wait"])
        self.assertTrue(self.adapter["steps"][1]["optional"],
                        "the Terms dialog dismissal must not fail a profile that already agreed")


if __name__ == "__main__":
    unittest.main()
