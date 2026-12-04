"""The guide side panel must show what the data file says, and nothing invented.

`extension/walkthroughs.json` is generated from `packs/mn/coverage.json`, so the
panel can never drift from the published coverage. These tests also keep the
manifest and the panel's recorder messages wired to the same protocol the popup
uses, since a mismatch is invisible until a human is mid-recording.
"""

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build_coverage  # noqa: E402
import open_guide  # noqa: E402

EXTENSION = os.path.join(ROOT, "extension")


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


class WalkthroughDataTests(unittest.TestCase):
    def setUp(self):
        self.data = build_coverage.load(ROOT)
        self.rendered = json.loads(build_coverage.render_walkthroughs(self.data))

    def test_the_committed_file_matches_the_data_source(self):
        committed = read(os.path.join(EXTENSION, "walkthroughs.json"))
        self.assertEqual(committed, build_coverage.render_walkthroughs(self.data),
                         "run python3 scripts/build_coverage.py")

    def test_every_site_needing_a_recording_can_actually_be_recorded(self):
        pending = [site for site in self.rendered["sites"] if site["status"] == "needs_recording"]
        self.assertTrue(pending, "no site is waiting on a recording")
        for site in pending:
            with self.subTest(site=site["id"]):
                self.assertGreaterEqual(len(site["steps"]), 3, "a recording needs real steps")
                self.assertTrue(site["entry_url"].startswith("https://"))
                self.assertTrue(site["landmark"], "the owner needs a landmark to search")
                self.assertTrue(site["adapter"], "the adapter it will fill in must be named")

    def test_the_panel_carries_the_disclaimer(self):
        self.assertIn("NOT A TITLE SEARCH", self.rendered["disclaimer"])

    def test_synthetic_fixtures_never_reach_the_panel(self):
        broken = json.loads(json.dumps(self.data))
        broken.setdefault("fixtures", []).append({
            "id": "fake_tax", "label": "Fake", "status": "recorded", "synthetic": True,
            "recorder_entry": "https://example.gov/", "landmark": "1 Fake St",
        })
        rendered = json.loads(build_coverage.render_walkthroughs(broken))
        self.assertEqual([site["id"] for site in rendered["sites"] if site["id"] == "fake_tax"], [])


class PanelWiringTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(read(os.path.join(EXTENSION, "manifest.json")))
        self.guide_html = read(os.path.join(EXTENSION, "guide.html"))
        self.guide_js = read(os.path.join(EXTENSION, "guide.js"))
        self.popup_js = read(os.path.join(EXTENSION, "popup.js"))

    def test_the_manifest_registers_the_side_panel(self):
        self.assertEqual(self.manifest["side_panel"]["default_path"], "guide.html")
        self.assertIn("sidePanel", self.manifest["permissions"])
        self.assertTrue(os.path.isfile(os.path.join(EXTENSION, "guide.html")))

    def test_the_panel_reads_generated_data_only(self):
        """One fetch, of the generated bundle — never the data file itself."""
        self.assertIn('getURL("walkthroughs.json")', self.guide_js)
        self.assertEqual(self.guide_js.count("fetch("), 1)
        self.assertIn("guide.js", self.guide_html)

    def test_the_panel_uses_the_same_recorder_protocol_as_the_popup(self):
        for message in ("tak:start", "tak:stop", "tak:capture-fields", "tak:download"):
            self.assertIn(message, self.guide_js, message)
        self.assertIn("tak:capture-fields", self.popup_js)

    def test_the_popup_can_open_the_panel(self):
        self.assertIn("chrome.sidePanel.open", self.popup_js)
        self.assertIn('id="guide"', read(os.path.join(EXTENSION, "popup.html")))

    def test_the_panel_never_navigates_without_a_click(self):
        """Only the Open portal button creates a tab, and it needs a click."""
        self.assertEqual(self.guide_js.count("chrome.tabs.create"), 1)
        self.assertIn('$("open").addEventListener("click"', self.guide_js)

    def test_the_panel_says_so_when_a_recording_captured_no_results(self):
        self.assertIn("you stopped on the search form", self.guide_js)


class LauncherTests(unittest.TestCase):
    def test_the_extension_id_is_chromes_unpacked_id(self):
        identifier = open_guide.extension_id(EXTENSION)
        self.assertEqual(len(identifier), 32)
        self.assertTrue(all("a" <= char <= "p" for char in identifier), identifier)
        self.assertEqual(identifier, open_guide.extension_id(EXTENSION))

    def test_the_launcher_prefers_a_portal_that_needs_recording(self):
        sites = [
            {"id": "done", "status": "automated", "landmark": "x", "entry_url": "https://a"},
            {"id": "todo", "status": "needs_recording", "landmark": "y", "entry_url": "https://b"},
        ]
        self.assertEqual(open_guide.pick_site(sites, None)["id"], "todo")
        self.assertEqual(open_guide.pick_site(sites, "done")["id"], "done")

    def test_the_launcher_uses_a_dedicated_profile_and_the_extension(self):
        source = read(os.path.join(ROOT, "scripts", "open_guide.py"))
        self.assertIn("--user-data-dir=", source)
        self.assertIn("--load-extension=", source)
        self.assertIn("DisableLoadExtensionCommandLineSwitch", source)
        self.assertIn("browser-profile", source)


if __name__ == "__main__":
    unittest.main()
