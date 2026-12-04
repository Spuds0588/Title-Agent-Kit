"""A click that opens the record in a new tab must not strand the recipe.

Scott's tax detail opens from a dropdown option in a popup; the results tab never
shows it. The runner has to notice the new page target and read that tab instead.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))

import runner  # noqa: E402

SEARCH_TEXT = "Property ID\n275500460\nSelect to View\n"
TAX_TEXT = ("Owner Name:\nSUMMERGATE DEVELOPMENT LLC\n"
            "Property Address:\n2071 KESTREL DR\n"
            "Tax Year:\n2026\n")

ADAPTER = {
    "id": "scott_tax",
    "steps": [
        {"action": "click", "selector": "#openTax"},
        {"action": "wait", "seconds": 0.0},
    ],
    "extract": {"strategy": "labeled_lines",
                "labels": {"owner_name": "Owner Name",
                           "property_address": "Property Address",
                           "tax_year": "Tax Year"}},
}


class FakeChrome:
    """A page that may open one popup when clicked."""

    def __init__(self, popup: bool):
        self.pages = [{"id": "A", "url": "https://www2.co.scott.mn.us/results",
                       "text": SEARCH_TEXT}]
        self.popup = popup
        self.followed = []

    def page_ids(self):
        return {page["id"] for page in self.pages}

    def follow_popup(self, before):
        fresh = [page for page in self.pages if page["id"] not in before]
        if not fresh:
            return None
        self.followed.append(fresh[-1]["url"])
        return fresh[-1]["url"]

    def _current(self):
        return self.pages[-1]

    def navigate(self, url, settle=0.0):
        self._current()["url"] = url

    def fill(self, selector, value):
        return None

    def type_text(self, selector, value, delay=0.03):
        return None

    def click(self, selector):
        if self.popup:
            self.pages.append({"id": "B", "url":
                               "https://publicaccess.scottcountymn.gov/Datalets/Datalet.aspx",
                               "text": TAX_TEXT})

    def press(self, key, selector=None):
        return None

    def wait_for_selector(self, selector, timeout=15.0):
        return True

    def body_text(self):
        return self._current()["text"]

    def evaluate(self, expression, await_promise=True):
        if "location.href" in expression:
            return self._current()["url"]
        return None

    def screenshot(self, path, full_page=False):
        return path


class PopupTests(unittest.TestCase):
    def test_a_new_tab_becomes_the_page_the_recipe_reads(self):
        chrome = FakeChrome(popup=True)
        result = runner.run_adapter(chrome, ADAPTER, {}, None, runner.DEFAULT_RAILS)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["fields"]["owner_name"], "SUMMERGATE DEVELOPMENT LLC")
        self.assertEqual(result["fields"]["tax_year"], "2026")
        self.assertTrue(chrome.followed, "the runner stayed on the results tab")
        self.assertIn("Datalet", chrome.followed[0])

    def test_without_a_popup_the_same_recipe_reads_the_original_page(self):
        chrome = FakeChrome(popup=False)
        result = runner.run_adapter(chrome, ADAPTER, {}, None, runner.DEFAULT_RAILS)
        self.assertEqual(chrome.followed, [])
        self.assertNotIn("owner_name", {
            key: value for key, value in result["fields"].items() if value})


if __name__ == "__main__":
    unittest.main()
