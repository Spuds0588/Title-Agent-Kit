"""A labeled_table adapter can read a value printed after an inline label.

Anoka's GCS datalet prints the parcel id as `PARID: 06-31-24-33-0108` in a heading
rather than a table row, so the table strategy needs one text read as well.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))

import runner  # noqa: E402


class InlineFieldTests(unittest.TestCase):
    def test_inline_label_is_read_from_the_page_text(self):
        text = ("Self Service\nBasic Search\nPARID: 06-31-24-33-0108\n"
                "ANOKA COUNTY OF\t2100 3RD AVE\nTax Year:\t2026\n")
        found = runner.inline_fields(text, {"parcel_id": {"inline": "PARID"},
                                            "owner_name": {"row": "Name", "cell": 1},
                                            "tax_year": {"inline": "Tax Year"}})
        self.assertEqual(found["parcel_id"], "06-31-24-33-0108")
        self.assertEqual(found["tax_year"], "2026")
        self.assertNotIn("owner_name", found)

    def test_an_absent_inline_label_contributes_nothing(self):
        self.assertEqual(runner.inline_fields("no identifiers here",
                                              {"parcel_id": {"inline": "PARID"}}), {})

    def test_the_anoka_adapter_declares_the_labels_its_page_really_has(self):
        import json
        with open(os.path.join(ROOT, "packs", "mn", "rpa", "adapters", "anoka_tax.json"),
                  "r", encoding="utf-8") as handle:
            adapter = json.load(handle)
        self.assertEqual(adapter["extract"]["strategy"], "labeled_table")
        self.assertEqual(adapter["extract"]["fields"]["parcel_id"], {"inline": "PARID"})
        self.assertEqual(adapter["extract"]["fields"]["owner_name"]["row"], "Name")
        placeholders = [step.get("value") for step in adapter["steps"] if step.get("action") == "fill"]
        self.assertEqual(placeholders, ["{{house_number}}", "{{street}}"])


if __name__ == "__main__":
    unittest.main()
