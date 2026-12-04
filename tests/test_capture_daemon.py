"""The desktop recorder replaces the Chrome extension: no extension, no install step.

These tests pin the pieces that made the extension painful:
- steps must survive navigation (the page script keeps events in sessionStorage),
- typing the same field twice keeps the last value, and a form submit is not a step,
- the recipe lands in recordings/ with the portal's own host and id,
- the app serves the instructions UI and the site list.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import capture_daemon as daemon  # noqa: E402


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


SITE = {
    "id": "ramsey_tax",
    "label": "Ramsey County (Beacon)",
    "status": "needs_recording",
    "entry_url": "https://beacon.schneidercorp.com/application.aspx?app=RamseyCountyMN",
    "landmark": "15 Kellogg Blvd W, Saint Paul (parcel 062822130220)",
    "steps": ["Open the portal", "Search the landmark", "Open the parcel"],
}

EVENTS = [
    {"type": "input", "selector": "#txtParcelID", "value": "06", "label": "Parcel ID"},
    {"type": "input", "selector": "#txtParcelID", "value": "062822130220", "label": "Parcel ID"},
    {"type": "click", "selector": "#btnSearch", "text": "Search"},
    {"type": "submit", "selector": "#aspnetForm", "text": "form submit"},
    {"type": "click", "selector": "#gvwParcel_ctl02_imgBtn2", "text": "062822130220"},
]

PAGES = [
    {"url": "https://beacon.schneidercorp.com/application.aspx?app=RamseyCountyMN&PageType=Search",
     "title": "Beacon - Ramsey County, MN - Search", "captured_utc": "2026-12-04T18:00:00Z"},
    {"url": "https://beacon.schneidercorp.com/application.aspx?AppID=959&PageTypeID=4",
     "title": "Beacon - Ramsey County, MN - Property Tax: 062822130220",
     "captured_utc": "2026-12-04T18:00:20Z"},
]

FIELDS = [{"label": "Parcel ID", "value": "062822130220"},
          {"label": "Property Address", "value": "15 KELLOGG BLVD W"},
          {"label": "Owner", "value": "RAMSEY COUNTY"}]


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.recipe = daemon.build_recipe(SITE, EVENTS, PAGES, FIELDS, "2026-12-04T18:01:00Z")

    def test_typing_the_same_field_keeps_the_last_value_once(self):
        fills = [step for step in self.recipe["steps"] if step["action"] == "fill"]
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]["value"], "062822130220")

    def test_clicks_are_kept_in_order_without_the_form_submit(self):
        clicks = [step["selector"] for step in self.recipe["steps"] if step["action"] == "click"]
        self.assertEqual(clicks, ["#btnSearch", "#gvwParcel_ctl02_imgBtn2"])
        self.assertNotIn("#aspnetForm", json.dumps(self.recipe["steps"]))

    def test_the_recipe_is_named_for_the_portal_and_never_claims_verification(self):
        self.assertEqual(self.recipe["id"], "beacon_tax")
        self.assertEqual(self.recipe["portal_host"], "beacon.schneidercorp.com")
        self.assertIsNone(self.recipe["verified_utc"])
        self.assertEqual(self.recipe["site_id"], "ramsey_tax")
        self.assertEqual(self.recipe["start_url"], SITE["entry_url"])

    def test_captured_fields_travel_with_the_recipe(self):
        self.assertEqual(self.recipe["page_fields"], FIELDS)
        self.assertEqual(len(self.recipe["captured_fields"]), 2)

    def test_extension_pages_are_not_part_of_the_lookup(self):
        pages = PAGES + [{"url": "chrome-extension://abc/guide.html", "title": "guide"}]
        recipe = daemon.build_recipe(SITE, EVENTS, pages, FIELDS, "2026-12-04T18:01:00Z")
        self.assertTrue(all(page["url"].startswith("https://") for page in recipe["pages"]))

    def test_the_recipe_is_written_to_a_readable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = daemon.write_recipe(self.recipe, tmp)
            self.assertTrue(os.path.basename(path).startswith("ramsey_tax-"))
            self.assertTrue(path.endswith(".json"))
            self.assertEqual(json.loads(read(path))["id"], "beacon_tax")


class TabFollowingTests(unittest.TestCase):
    """Scott's tax page opens in a popup; the recorder must move with the owner."""

    def setUp(self):
        self.session = daemon.Session(dict(SITE))

    def target_ids(self, targets):
        with mock.patch.object(daemon, "http_json", return_value=targets):
            target = self.session._target()
        return target.get("id") if target else None

    def test_a_tab_that_just_opened_wins_over_the_entry_page(self):
        targets = [
            {"id": "A", "type": "page", "url": "https://beacon.schneidercorp.com/search"},
            {"id": "B", "type": "page", "url": "https://publicaccess.scottcountymn.gov/datalet"},
        ]
        self.assertEqual(self.target_ids(targets), "B")

    def test_it_stays_on_the_current_page_until_a_new_one_appears(self):
        self.session._seen_targets = {"A"}
        self.session._page = type("P", (), {"target": {"id": "A"}})()
        targets = [{"id": "A", "type": "page", "url": "https://beacon.schneidercorp.com/"}]
        self.assertEqual(self.target_ids(targets), "A")

    def test_background_targets_are_not_recorded(self):
        targets = [{"id": "A", "type": "page", "url": "https://example.gov/"},
                   {"id": "S", "type": "service_worker", "url": "https://example.gov/sw.js"}]
        self.assertEqual(self.target_ids(targets), "A")


class PageScriptTests(unittest.TestCase):
    def setUp(self):
        self.script = read(os.path.join(ROOT, "recorder", "recorder.js"))

    def test_events_survive_navigation(self):
        self.assertIn("sessionStorage", self.script)
        self.assertIn("__TAK_DRAIN", self.script)

    def test_the_contract_the_daemon_calls_exists(self):
        for hook in ("__TAK_STATE", "__TAK_DRAIN", "__TAK_CAPTURE", "__TAK_RECORDER__"):
            self.assertIn(hook, self.script)

    def test_it_does_not_depend_on_the_extension_apis(self):
        self.assertNotIn("chrome.runtime", self.script)
        self.assertNotIn("chrome.storage", self.script)

    def test_th_label_rows_are_read_as_fields(self):
        """Beacon prints label/value rows as <th>label</th><td>value</td>."""
        self.assertIn("cells.every", self.script)

    def test_the_instructions_are_docked_inside_the_portal_page(self):
        """One window: the panel is injected beside the page, not a second app window."""
        self.assertIn("__tak-panel-host", self.script)
        self.assertIn("Done — save recording", self.script)
        self.assertIn("attachShadow", self.script)
        self.assertIn("window.__TAK_SITE", self.script)

    def test_panel_clicks_and_typing_are_never_recorded_as_steps(self):
        self.assertIn("fromPanel", self.script)
        self.assertGreaterEqual(self.script.count("if (fromPanel(event)) return;"), 4)

    def test_the_panel_reserves_its_width_instead_of_covering_the_page(self):
        """The sidebar must reflow the portal beside it, not sit on top of it."""
        self.assertIn("setReserved", self.script)
        self.assertIn("style.marginRight", self.script)
        self.assertIn("PANEL_WIDTH", self.script)

    def test_the_panel_posts_to_the_daemon_that_injected_it(self):
        self.assertIn("window.__TAK_DAEMON", self.script)
        self.assertIn('post("/done"', self.script)


class InjectedScriptTests(unittest.TestCase):
    def test_the_daemon_injects_the_panel_data_and_its_own_port(self):
        script = daemon.Session(SITE, ui_port=8899).page_script()
        self.assertIn('"id": "ramsey_tax"', script)
        self.assertIn("Search the landmark", script)
        self.assertIn('window.__TAK_DAEMON = "http://127.0.0.1:8899"', script)
        self.assertIn("__TAK_RECORDER__", script)

    def test_a_search_page_is_refused_instead_of_saved(self):
        """Zero result fields keeps recording: that is the search page, not the parcel."""
        session = daemon.Session(SITE)
        session.recording = True
        session.events = [{"type": "input", "selector": "#q", "value": "06"}]

        class StubPage:
            target = {"id": "stub"}

            def evaluate(self, _script):
                return []

        session._page = StubPage()
        session.page = lambda: session._page
        session._drop_page = lambda: None
        state = session.done()
        self.assertIn("result fields", state.get("error", ""))
        self.assertTrue(session.recording)
        self.assertIsNone(session.saved_path)


class UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        daemon.SITES = daemon.load_sites()
        daemon.SESSION = None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), daemon.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as response:
            return response.read().decode("utf-8")

    def test_the_instructions_ui_is_served(self):
        page = self.get("/")
        for needle in ("Restart recording", "Done — save recording", "Portal", "step",
                       "docked inside the portal window"):
            self.assertIn(needle, page)

    def test_the_panel_can_post_here_from_the_portal_origin(self):
        """The docked panel is a script on the county's origin, so answers carry CORS."""
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/status", timeout=5) as response:
            self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "*")

    def test_the_app_auto_starts_the_first_pending_portal(self):
        """No Start button in the flow: opening the app begins the recording."""
        source = read(os.path.join(ROOT, "scripts", "capture_daemon.py"))
        self.assertIn("auto-started", source)
        self.assertIn("start_site=pick_site", source)

    def test_the_site_list_is_served_from_the_generated_walkthroughs(self):
        payload = json.loads(self.get("/sites"))
        ids = [site["id"] for site in payload["sites"]]
        self.assertIn("ramsey_tax", ids)
        self.assertNotIn("fictional_county", ids)

    def test_the_steps_ship_with_the_site_list_so_they_show_before_start(self):
        """The panel must show what to do before the chrome window opens."""
        payload = json.loads(self.get("/sites"))
        pending = [site for site in payload["sites"] if site["status"] == "needs_recording"]
        self.assertTrue(pending, "the committed data should still have a portal to record")
        for site in pending:
            self.assertTrue(site.get("steps"), site["id"])
            self.assertTrue(site.get("landmark"), site["id"])
        self.assertIn("renderSelectedSite", read(os.path.join(ROOT, "recorder", "index.html")))

    def test_status_is_empty_before_a_session(self):
        self.assertEqual(json.loads(self.get("/status")), {})


class SitePickerTests(unittest.TestCase):
    def test_the_first_portal_needing_a_recording_is_the_default(self):
        sites = daemon.load_sites()
        chosen = daemon.pick_site(sites, None)
        self.assertEqual(chosen["status"], "needs_recording")

    def test_an_unknown_site_is_refused(self):
        with self.assertRaises(SystemExit):
            daemon.pick_site(daemon.load_sites(), "not_a_portal")


if __name__ == "__main__":
    unittest.main()
