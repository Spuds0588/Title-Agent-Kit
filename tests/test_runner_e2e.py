"""End-to-end test of the CDP runner against a local mock portal.

This is the test that proves the automation engine actually drives a browser:
launch Chrome, navigate, fill a field, click search, extract labelled values,
save a screenshot. It never touches a government site — the "portal" is a file
written to a temp directory — so it is safe and fast to run in CI.
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))

import cdp  # noqa: E402
import runner  # noqa: E402

MOCK_PORTAL = """<!DOCTYPE html>
<html><head><title>Mock County Property Search</title></head>
<body>
  <h1>Property Search</h1>
  <form id="searchform" onsubmit="return false">
    <label for="pid">Parcel ID</label>
    <input id="pid" name="pid" type="text">
    <button id="go" type="button">Search</button>
  </form>
  <pre id="out"></pre>
  <a id="details" href="/Business/SearchDetails?filingGuid=abc123">Details</a>
  <script>
    document.getElementById('go').addEventListener('click', function () {
      var pid = document.getElementById('pid').value;
      document.getElementById('out').textContent =
        'Property ID number: ' + pid + '\\n' +
        'Owner name:\\nACME HOLDINGS LLC\\n' +
        'Abstract or Torrens:\\nTORRENS\\n' +
        'Total Tax:\\n$1,234.00\\n';
    });
  </script>
</body></html>
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LabelExtractionTests(unittest.TestCase):
    """Pure-function coverage of the label-anchored extractor."""

    TEXT = (
        "Property ID number:\n22-029-24-42-0128\n"
        "Owner name:\nBIT NLG III INVESTORS LLC\n"
        "Taxpayer name and address:\nBIT NLG III INVESTORS LLC\n"
        "C/O HINES INTERNS LP\n90 S 7TH ST STE #700\nMINNEAPOLIS MN 55402\n"
        "Abstract or Torrens:\nTORRENS\n"
        "Total Tax:\n$18.27\n"
    )

    def test_single_line_labels(self):
        found = runner.labelled_lines(self.TEXT, {
            "property_id": "Property ID number",
            "owner_name": "Owner name",
            "land_system": "Abstract or Torrens",
            "total_tax": "Total Tax",
        })
        self.assertEqual(found["owner_name"], "BIT NLG III INVESTORS LLC")
        self.assertEqual(found["land_system"], "TORRENS")
        self.assertEqual(found["total_tax"], "$18.27")

    def test_parenthetical_label_with_inline_value(self):
        """Hennepin prints '1st half tax (due 05/15/2026)\t$18.27'."""
        text = "2026 taxes\n1st half tax (due 05/15/2026)\t$18.27\n2nd half tax (due 10/15/2026)\t$0.00\n"
        found = runner.labelled_lines(text, {
            "first_half_tax": "1st half tax",
            "second_half_tax": "2nd half tax",
        })
        self.assertEqual(found["first_half_tax"], "$18.27")
        self.assertEqual(found["second_half_tax"], "$0.00")

    def test_blank_value_does_not_absorb_the_next_label(self):
        """Hennepin prints 'Total special assessments:' with nothing after it."""
        text = "Total special assessments:\nSolid waste fee:\n$0.00\nTotal Tax:\n$18.27\n"
        found = runner.labelled_lines(text, {
            "total_special_assessments": "Total special assessments",
            "solid_waste_fee": "Solid waste fee",
            "total_tax": "Total Tax",
        })
        self.assertNotIn("total_special_assessments", found)
        self.assertEqual(found["solid_waste_fee"], "$0.00")
        self.assertEqual(found["total_tax"], "$18.27")

    def test_label_does_not_match_a_longer_word(self):
        text = "Total Taxes:\n$99.00\n"
        found = runner.labelled_lines(text, {"total_tax": "Total Tax"})
        self.assertNotIn("total_tax", found)

    def test_multiline_label(self):
        found = runner.labelled_lines(
            self.TEXT,
            {"taxpayer_name_and_address": "Taxpayer name and address"},
            multiline=["taxpayer_name_and_address"],
        )
        self.assertIn("BIT NLG III INVESTORS LLC", found["taxpayer_name_and_address"])
        self.assertIn("MINNEAPOLIS", found["taxpayer_name_and_address"])

    def test_missing_label_returns_nothing(self):
        found = runner.labelled_lines(self.TEXT, {"homestead": "Homestead status"})
        self.assertNotIn("homestead", found)


class AddressParsingTests(unittest.TestCase):
    def test_house_and_street(self):
        parts = runner.parse_address("350 5th Street North, Minneapolis")
        self.assertEqual(parts["house_number"], "350")
        self.assertEqual(parts["street"], "5th")

    def test_non_numeric_address(self):
        parts = runner.parse_address("Lot 4 Block 2")
        self.assertEqual(parts["house_number"], "")
        self.assertEqual(parts["street_full"], "Lot 4 Block 2")


class TemplateTests(unittest.TestCase):
    def test_placeholders_render(self):
        self.assertEqual(runner.render("pid={{parcel_id}}", {"parcel_id": "ABC"}).strip(), "pid=ABC")
        self.assertEqual(runner.render("x={{missing}}", {}), "x=")


class FrameTests(unittest.TestCase):
    def test_client_frames_are_masked_and_round_trip(self):
        payload = b'{"id":1,"method":"Page.navigate"}'
        frame = cdp.WebSocket.encode_frame(payload, 0x1, mask=b"\x01\x02\x03\x04")
        self.assertTrue(frame[1] & 0x80, "client frame must set the mask bit")
        length = frame[1] & 0x7F
        self.assertEqual(length, len(payload))
        mask = frame[2:6]
        body = frame[6:]
        unmasked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(body))
        self.assertEqual(unmasked, payload)

    def test_long_payload_uses_extended_length(self):
        payload = b"x" * 300
        frame = cdp.WebSocket.encode_frame(payload, 0x1, mask=b"\x00\x00\x00\x00")
        self.assertEqual(frame[1] & 0x7F, 126)


@unittest.skipUnless(cdp.find_browser(), "Chrome/Edge not installed")
class RunnerEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tak-e2e-")
        self.portal = os.path.join(self.tmp, "portal.html")
        with open(self.portal, "w", encoding="utf-8") as handle:
            handle.write(MOCK_PORTAL)
        self.adapter = {
            "id": "mock_tax",
            "portal_host": "127.0.0.1",
            "portal_name": "Mock portal",
            "target_kind": "parcel",
            "start_url": "file://" + self.portal,
            "verified_utc": None,
            "steps": [
                {"action": "navigate", "url": "file://" + self.portal, "settle": 0.2},
                {"action": "fill", "selector": "#pid", "value": "{{parcel_id}}"},
                {"action": "click", "selector": "#go"},
                {"action": "wait", "seconds": 0.3},
            ],
            "extract": {
                "strategy": "labeled_lines",
                "labels": {
                    "owner_name": "Owner name",
                    "land_system": "Abstract or Torrens",
                    "total_tax": "Total Tax",
                },
            },
        }
        self.adapter_path = os.path.join(self.tmp, "mock_tax.json")
        with open(self.adapter_path, "w", encoding="utf-8") as handle:
            json.dump(self.adapter, handle)
        self.order_dir = os.path.join(self.tmp, "orders", "mock-1")

    def test_full_lookup_produces_fields_and_screenshot(self):
        port = free_port()
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "packs", "mn", "rpa", "runner.py"),
                "--adapter", self.adapter_path,
                "--parcel", "12-34-56-78-0001",
                "--order-dir", self.order_dir,
                "--headless", "--port", str(port), "--json",
            ],
            capture_output=True, text=True, timeout=180, check=False,
        )
        self.assertEqual(result.returncode, 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        payload = json.loads(result.stdout)
        outcome = payload["results"][0]
        self.assertEqual(outcome["status"], "ok", outcome)
        self.assertEqual(outcome["fields"]["owner_name"], "ACME HOLDINGS LLC")
        self.assertEqual(outcome["fields"]["land_system"], "TORRENS")
        self.assertEqual(outcome["fields"]["total_tax"], "$1,234.00")

        artifacts = os.path.join(self.order_dir, "02_public_checks")
        pngs = [name for name in os.listdir(artifacts) if name.endswith(".png")]
        self.assertEqual(len(pngs), 1, os.listdir(artifacts))
        self.assertGreater(os.path.getsize(os.path.join(artifacts, pngs[0])), 1000)
        self.assertTrue(any(name.startswith("mock_tax-") and name.endswith(".json")
                            for name in os.listdir(artifacts)))

    def test_css_attribute_extraction_returns_href(self):
        """Regression: href attributes were silently dropped, so MNSOS details_href
        returned the link text ('Details') instead of the URL."""
        adapter = dict(self.adapter)
        adapter["id"] = "mock_href"
        adapter["extract"] = {
            "strategy": "css",
            "selectors": {
                "details_href": {"selector": "#details", "attribute": "href"},
                "link_text": "#details",
            },
        }
        adapter_path = os.path.join(self.tmp, "mock_href.json")
        with open(adapter_path, "w", encoding="utf-8") as handle:
            json.dump(adapter, handle)
        port = free_port()
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "packs", "mn", "rpa", "runner.py"),
                "--adapter", adapter_path,
                "--parcel", "12-34-56-78-0001",
                "--order-dir", os.path.join(self.tmp, "orders", "href"),
                "--headless", "--port", str(port), "--json",
            ],
            capture_output=True, text=True, timeout=180, check=False,
        )
        self.assertEqual(result.returncode, 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
        fields = json.loads(result.stdout)["results"][0]["fields"]
        self.assertEqual(fields["details_href"], "/Business/SearchDetails?filingGuid=abc123")
        self.assertEqual(fields["link_text"], "Details")


if __name__ == "__main__":
    unittest.main()
