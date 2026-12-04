"""Runs the recorder's real results-page capture in headless Chrome.

This is deliberately not a re-implementation of the logic: the test injects
`extension/content.js` verbatim into a page it did not originate, calls the
function the content script exposes, and asserts on what it captured. If the
capture code breaks, this fails; if someone edits a copy of the logic somewhere
else, this still tests the shipped file.

The page is a fixture under tests/fixtures/, not a government site, so the test
is safe and fast.
"""

import json
import os
import shutil
import socket
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))

import cdp  # noqa: E402

CONTENT_JS = os.path.join(ROOT, "extension", "content.js")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "results_page.html")

# The content script expects the extension runtime. Only the no-op surface it
# touches is stubbed; the capture logic itself is untouched.
CHROME_STUB = """
window.chrome = {
  runtime: {
    lastError: null,
    sendMessage: function () {},
    onMessage: { addListener: function () {} }
  }
};
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(cdp.find_browser(), "no Chrome/Edge binary available")
class RecorderCaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tak-capture-")
        with open(CONTENT_JS, "r", encoding="utf-8") as handle:
            source = handle.read()
        cls.chrome = cdp.Chrome(
            profile_dir=os.path.join(cls.tmp, "profile"), port=free_port(), headless=True
        )
        cls.chrome.start()
        cls.chrome.attach("file://" + FIXTURE)
        cls.chrome.evaluate(CHROME_STUB)
        cls.chrome.evaluate(source)  # the shipped content script, unmodified
        cls.pairs = cls.chrome.evaluate("window.__takCaptureFields()") or []
        cls.by_label = {pair["label"].lower(): pair["value"] for pair in cls.pairs}

    @classmethod
    def tearDownClass(cls):
        try:
            cls.chrome.close()
        finally:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_content_script_exposes_the_capture_hook(self):
        enabled = self.chrome.evaluate("typeof window.__takCaptureFields === 'function'")
        self.assertTrue(enabled, "content.js did not load or did not expose the capture hook")

    def test_definition_list_labels_are_captured(self):
        self.assertEqual(self.by_label["parcel id"], "22-029-24-42-0128")
        self.assertEqual(self.by_label["owner"], "RAMSEY COUNTY")
        self.assertEqual(self.by_label["property address"], "15 KELLOGG BLVD W")
        self.assertEqual(self.by_label["abstract or torrens"], "Torrens")

    def test_table_body_row_is_captured_but_header_row_is_not(self):
        self.assertEqual(self.by_label["total tax"], "$1,234.56")
        self.assertNotIn("business name", self.by_label, "a <th> header row is not a label/value pair")

    def test_label_for_inputs_are_captured(self):
        self.assertEqual(self.by_label["tax year (search field)"], "2026")

    def test_colon_separated_lines_are_captured(self):
        self.assertEqual(self.by_label["assessed value"], "$250,000")
        self.assertEqual(self.by_label["delinquent"], "No")

    def test_duplicate_labels_keep_the_first_value(self):
        owners = [pair for pair in self.pairs if pair["label"].lower() == "owner"]
        self.assertEqual(len(owners), 1, owners)
        self.assertEqual(owners[0]["value"], "RAMSEY COUNTY")

    def test_empty_values_are_not_exported(self):
        self.assertNotIn("vacant", self.by_label)
        self.assertNotIn("empty field", self.by_label)
        self.assertTrue(all(pair["value"].strip() for pair in self.pairs))

    def test_sensitive_values_are_redacted(self):
        self.assertEqual(self.by_label["taxpayer id"], "[redacted]", "SSN-shaped value leaked")
        self.assertEqual(self.by_label["loan number"], "[redacted]", "loan number leaked")
        serialized = json.dumps(self.pairs)
        for secret in ("123-45-6789", "999-888-777"):
            self.assertNotIn(secret, serialized)

    def test_capture_is_bounded_and_well_shaped(self):
        self.assertLessEqual(len(self.pairs), 250)
        for pair in self.pairs:
            self.assertIsInstance(pair["label"], str)
            self.assertIsInstance(pair["value"], str)
            self.assertGreaterEqual(len(pair["label"]), 2)
            self.assertLessEqual(len(pair["value"]), 200)


if __name__ == "__main__":
    unittest.main()
