"""Tests for scripts/validate.py and the data it guards."""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import validate as v  # noqa: E402


class RepoValidationTests(unittest.TestCase):
    def test_repository_is_valid(self):
        problems = v.validate(ROOT)
        self.assertEqual(problems.items, [], "\n".join(problems.items))

    def test_87_counties(self):
        with open(os.path.join(ROOT, "packs", "mn", "counties.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["county_count"], 87)
        self.assertEqual(len(data["counties"]), 87)

    def test_every_adapter_referenced_by_a_county_exists(self):
        with open(os.path.join(ROOT, "packs", "mn", "counties.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        adapters_dir = os.path.join(ROOT, "packs", "mn", "rpa", "adapters")
        for county in data["counties"]:
            if county.get("adapter"):
                self.assertTrue(os.path.isfile(os.path.join(adapters_dir, county["adapter"])),
                                county["name"])

    def test_metro_counties_are_wired(self):
        with open(os.path.join(ROOT, "packs", "mn", "counties.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        by_name = {county["name"]: county for county in data["counties"]}
        for name in ("Hennepin", "Ramsey", "Dakota", "Anoka", "Washington", "Scott", "Carver"):
            self.assertIn(name, by_name)
            self.assertNotEqual(by_name[name]["tier"], "manual", name)
            self.assertTrue(by_name[name]["portal_url"].startswith("https://"))

    def test_manual_counties_do_not_pretend_to_have_portals(self):
        with open(os.path.join(ROOT, "packs", "mn", "counties.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        manual = [c for c in data["counties"] if c["tier"] == "manual"]
        # The exact number moves as portals are found; what must hold is that a manual
        # county never carries a URL and that most of the state is still manual.
        self.assertGreaterEqual(len(manual), 70, "too many counties claim a portal; check the batch")
        for county in manual:
            self.assertIsNone(county["portal_url"], county["name"])


class NegativeValidationTests(unittest.TestCase):
    def test_missing_file_is_reported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            problems = v.validate(tmp)
            self.assertTrue(problems)
            self.assertTrue(any("missing required file" in item for item in problems.items))

    def test_schema_type_mismatch_is_reported(self):
        problems = v.Problems()
        v.validate_node("nope", {"type": "integer"}, "x", problems)
        self.assertTrue(problems)

    def test_enum_violation_is_reported(self):
        problems = v.Problems()
        v.validate_node("maybe", {"enum": ["chat", "email"]}, "x", problems)
        self.assertTrue(problems)

    def test_additional_properties_rejected(self):
        problems = v.Problems()
        schema = {"type": "object", "additionalProperties": False,
                  "properties": {"a": {"type": "string"}}}
        v.validate_node({"a": "x", "b": "y"}, schema, "x", problems)
        self.assertTrue(any("unexpected property" in item for item in problems.items))


if __name__ == "__main__":
    unittest.main()
