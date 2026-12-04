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
        self.assertIn("start_sites=queue_sites", source)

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


SECOND_SITE = {
    "id": "carver_tax",
    "label": "Carver County",
    "status": "needs_recording",
    "entry_url": "https://gis.carvercountymn.gov/property/",
    "landmark": "600 E 4th St, Chaska (county government center)",
    "steps": ["Open the portal", "Search the landmark", "Open the parcel"],
}


class StubPage:
    """Stands in for the CDP page: the capture contract and nothing else."""

    def __init__(self, fields=None, url="https://beacon.schneidercorp.com/parcel"):
        self.target = {"id": "A"}
        self.fields = FIELDS if fields is None else fields
        self.url = url
        self.navigated = []
        self.evaluated = []

    def call(self, method, params=None):
        return {}

    def evaluate(self, script):
        self.evaluated.append(script)
        if "__TAK_CAPTURE" in script:
            return self.fields
        if "__TAK_STATE" in script:
            return {"url": self.url, "title": "parcel", "count": 0}
        return []

    def navigate(self, url):
        self.navigated.append(url)

    def close(self):
        return None


class QueueTests(unittest.TestCase):
    def test_a_queue_keeps_the_owners_order_and_drops_repeats(self):
        sites = daemon.load_sites()
        queue = daemon.queue_sites(sites, ["dakota_tax,mcro_courts", "dakota_tax"])
        self.assertEqual([site["id"] for site in queue], ["dakota_tax", "mcro_courts"])

    def test_without_a_queue_it_is_the_single_next_portal(self):
        queue = daemon.queue_sites(daemon.load_sites(), None)
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue[0]["status"], "needs_recording")

    def test_an_unknown_portal_in_a_queue_is_refused(self):
        with self.assertRaises(SystemExit):
            daemon.queue_sites(daemon.load_sites(), ["dakota_tax", "not_a_portal"])


class BatchRecordingTests(unittest.TestCase):
    """A batch saves each portal separately, then opens the next one."""

    def setUp(self):
        self.session = daemon.Session(dict(SITE), queue=[dict(SECOND_SITE)])
        self.session.recording = True
        self.session.events = [{"type": "input", "selector": "#txtParcelID",
                                "value": "062822130220"},
                               {"type": "click", "selector": "#btnSearch", "text": "Search"}]
        self.stub = StubPage()
        self.session.page = lambda: self.stub
        self.session._page = self.stub
        self.session._drop_page = lambda: setattr(self.session, "_page", None)
        self.recipes, self.batches = [], []

    def run_done(self, report=None):
        def fake_write(recipe, directory=None):
            self.recipes.append(recipe)
            return f"/tmp/{recipe['site_id']}.json"

        def fake_batch(saved, directory=None):
            self.batches.append(list(saved))
            return "/tmp/batch.json"

        with mock.patch.object(daemon, "write_recipe", fake_write), \
                mock.patch.object(daemon, "write_batch", fake_batch):
            return self.session.done(report)

    def test_the_panel_says_which_portal_of_how_many(self):
        self.assertEqual(self.session.queue_position(), {"index": 1, "total": 2})
        self.assertIn('"total": 2', self.session.page_script())

    def test_done_saves_this_county_and_names_the_next(self):
        state = self.run_done()
        self.assertFalse(state.get("error"))
        self.assertEqual([recipe["site_id"] for recipe in self.recipes], ["ramsey_tax"])
        self.assertEqual(state["next"], SECOND_SITE["label"])
        self.assertEqual(self.batches, [])
        self.assertEqual([entry["site"] for entry in state["saved"]], ["ramsey_tax"])

    def test_advance_opens_the_next_portal_as_a_fresh_recording(self):
        self.run_done()
        next_page = StubPage()
        with mock.patch.object(daemon, "page_targets", return_value=[self.stub.target]), \
                mock.patch.object(daemon, "close_tab") as closed, \
                mock.patch.object(daemon, "Page", return_value=next_page):
            state = self.session.advance()
        self.assertEqual(state["site"], "carver_tax")
        self.assertTrue(state["recording"])
        self.assertEqual(state["events"], 0)
        self.assertEqual(state["queue"], {"index": 2, "total": 2})
        self.assertEqual(next_page.navigated, [SECOND_SITE["entry_url"]])
        self.assertIn('"id": "carver_tax"', next_page.evaluated[0])
        closed.assert_not_called()

    def test_the_last_done_writes_the_batch_hand_off_and_finishes(self):
        self.run_done()
        with mock.patch.object(daemon, "page_targets", return_value=[self.stub.target]), \
                mock.patch.object(daemon, "close_tab"), \
                mock.patch.object(daemon, "Page", return_value=StubPage()):
            self.session.advance()
        self.session.events = [{"type": "input", "selector": "#q", "value": "600"},
                               {"type": "click", "selector": "#go", "text": "Search"}]
        state = self.run_done()
        self.assertTrue(state["complete"])
        self.assertIsNone(state.get("next"))
        self.assertEqual(state["batch_path"], "/tmp/batch.json")
        self.assertEqual([entry["site"] for entry in self.batches[0]],
                         ["ramsey_tax", "carver_tax"])
        self.assertEqual(len(self.recipes), 2)
        self.assertNotEqual(self.recipes[0]["site_id"], self.recipes[1]["site_id"])

    def test_the_batch_file_points_at_the_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = daemon.write_batch([{"site": "ramsey_tax", "file": "a.json"}], tmp)
            payload = json.loads(read(path))
            self.assertTrue(os.path.basename(path).startswith("batch-"))
            self.assertEqual(payload["next_step"], "python3 scripts/process_recordings.py")
            self.assertEqual(payload["recordings"][0]["site"], "ramsey_tax")

    def test_the_panel_offers_continue_instead_of_closing_mid_batch(self):
        script = read(os.path.join(ROOT, "recorder", "recorder.js"))
        self.assertIn("Done — save and continue", script)
        self.assertIn("ready for review", script)

    def test_done_reads_the_tab_that_pressed_it(self):
        """Dakota's PDF tab was the attached page; the panel's page has the data."""
        self.stub.fields = []
        state = self.run_done({
            "url": "https://gis.co.dakota.mn.us/PropertyInformation/",
            "title": "Property Information",
            "fields": FIELDS,
        })
        self.assertEqual(state["fields"], 3)
        self.assertEqual(self.recipes[0]["page_fields"], FIELDS)
        self.assertEqual(self.recipes[0]["pages"][-1]["url"],
                         "https://gis.co.dakota.mn.us/PropertyInformation/")

    def test_the_panel_sends_its_own_page_and_fields(self):
        script = read(os.path.join(ROOT, "recorder", "recorder.js"))
        self.assertIn('post("/done", here)', script)
        self.assertIn("window.location.href", script)


class WatchdogTests(unittest.TestCase):
    """A closed window must close the app, never resurrect the portal."""

    def test_closing_the_window_quits_instead_of_reopening(self):
        source = read(os.path.join(ROOT, "scripts", "capture_daemon.py"))
        self.assertNotIn("reopening the portal", source)
        self.assertNotIn("def reopen", source)
        self.assertIn("window is closed; quitting", source)

    def test_the_server_starts_the_watchdog(self):
        source = read(os.path.join(ROOT, "scripts", "capture_daemon.py"))
        self.assertIn("target=watch_browser", source)
        self.assertIn("APP_ALIVE.set()", source)

    def test_the_quit_path_survives_a_failing_browser_close(self):
        class Broken:
            saved = [{"site": "mcro_courts"}]
            batch_path = None

            def shutdown(self):
                raise RuntimeError("browser already gone")

        stopped = []
        daemon.SESSION = Broken()
        with mock.patch.object(daemon, "SERVER", None):
            with mock.patch.object(daemon, "APP_ALIVE", threading.Event()):
                daemon.stop_app(delay=0.0)
                deadline = __import__("time").time() + 2.0
                while __import__("time").time() < deadline and daemon.SESSION is not None:
                    __import__("time").sleep(0.02)
        self.assertIsNone(daemon.SESSION, "stop_app must clear the session even on error")
        self.assertFalse(stopped)


class FlagPage(StubPage):
    """A page that holds the Done the panel wrote, like a real tab does."""

    def __init__(self, flag):
        super().__init__()
        self.flag = flag

    def evaluate(self, script):
        self.evaluated.append(script)
        if "__TAK_FINISH" in script and "= null" in script:
            self.flag = None
            return None
        if "__TAK_FINISH" in script:
            return self.flag
        return super().evaluate(script)


class PageFlagDoneTests(unittest.TestCase):
    """Done must save even when the page cannot reach the recorder over HTTP."""

    def tearDown(self):
        daemon.SESSION = None

    def test_the_page_flag_is_read_and_cleared(self):
        page = FlagPage({"url": "https://publicaccess.courts.state.mn.us/Results",
                         "title": "Results", "fields": FIELDS})
        session = daemon.Session(dict(SITE))
        session._page = page
        report = session.finish_request()
        self.assertEqual(report["fields"], FIELDS)
        self.assertIsNone(page.flag, "the same Done would be saved a second time")

    def test_no_flag_means_nothing_to_save(self):
        session = daemon.Session(dict(SITE))
        session._page = FlagPage(None)
        self.assertIsNone(session.finish_request())

    def test_a_refusal_is_left_on_the_page_for_the_panel_to_read(self):
        class Refusing:
            site = dict(SITE)
            recording = True
            saved = []
            saved_path = None
            batch_path = None

            def done(self, report=None):
                return {"site": SITE["id"], "error": "No result fields on this tab"}

            def note(self, text):
                self.noted = text

        session = Refusing()
        daemon.SESSION = session
        state = daemon.finish_recording({"fields": []}, source="/done (page)")
        self.assertIn("No result fields", state["error"])
        self.assertIn("No result fields", session.noted)

    def test_the_daemon_polls_the_page_itself(self):
        source = read(os.path.join(ROOT, "scripts", "capture_daemon.py"))
        self.assertIn("target=watch_page", source)
        self.assertIn("finish_request", source)
        panel = read(os.path.join(ROOT, "recorder", "recorder.js"))
        self.assertIn("window.__TAK_FINISH = here", panel)
        self.assertNotIn("Could not reach the recorder", panel)

    def test_a_late_second_done_does_not_save_twice(self):
        session = daemon.Session(dict(SITE))
        session.recording = False
        session.saved_path = "recordings/ramsey_tax-x.json"
        self.assertTrue(session.done({}).get("already"))


class FakeSession:
    """Two-portal session without a browser, for the HTTP hand-off itself."""

    instances: list = []

    def __init__(self, site, profile=None, port=0, ui_port=0, queue=None):
        self.sites = [site] + list(queue or [])
        self.index = 0
        self.site = site
        self.saved = []
        self.closed = False
        self.recording = True
        self.batch_path = None
        FakeSession.instances.append(self)

    def status(self):
        return {"site": self.site.get("id"), "queue": {"index": self.index + 1,
                                                       "total": len(self.sites)},
                "recording": self.recording, "saved": list(self.saved),
                "fields": 3, "error": None}

    def start(self, url=None):
        return self.status()

    def poll(self):
        return self.status()

    def done(self, report=None):
        self.saved.append({"site": self.site.get("id")})
        self.recording = False
        if self.index + 1 < len(self.sites):
            return {**self.status(), "fields": 3, "steps": 2,
                    "next": self.sites[self.index + 1].get("label")}
        return {**self.status(), "fields": 3, "steps": 2, "complete": True,
                "batch_path": "/tmp/batch.json"}

    def advance(self):
        self.index += 1
        self.site = self.sites[self.index]
        self.recording = True
        return self.status()

    def cancel(self):
        self.recording = False
        return self.status()

    def shutdown(self):
        self.closed = True


class QueueHandoffTests(unittest.TestCase):
    """Done must open the next portal, and the last Done must actually quit."""

    def setUp(self):
        self.sites = [dict(SITE), dict(SECOND_SITE)]
        daemon.SESSION = None
        FakeSession.instances = []
        self.patches = [mock.patch.object(daemon, "Session", FakeSession),
                        mock.patch.object(daemon, "stop_app", daemon.stop_app)]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()

    def post(self, port, path):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                         data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def wait_for(self, predicate, seconds=6.0):
        deadline = __import__("time").time() + seconds
        while __import__("time").time() < deadline:
            if predicate():
                return True
            __import__("time").time()
            __import__("time").sleep(0.1)
        return predicate()

    def start_server(self, port):
        thread = threading.Thread(target=daemon.serve,
                                  args=(port, self.sites),
                                  kwargs={"open_browser": False,
                                          "start_sites": self.sites,
                                          "profile": "/tmp/unused"},
                                  daemon=True)
        thread.start()
        self.assertTrue(self.wait_for(lambda: FakeSession.instances, 5.0),
                        "the server never started a session")
        return thread

    def free_port(self):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def test_done_moves_to_the_next_portal_then_quits(self):
        port = self.free_port()
        thread = self.start_server(port)
        first = self.post(port, "/done")
        self.assertEqual(first["next"], SECOND_SITE["label"])
        session = FakeSession.instances[-1]
        self.assertTrue(self.wait_for(lambda: session.site["id"] == SECOND_SITE["id"], 5.0),
                        "the queue never advanced to the second portal")
        second = self.post(port, "/done")
        self.assertTrue(second["complete"])
        self.assertTrue(self.wait_for(lambda: session.closed, 6.0),
                        "the last Done did not close the browser")
        self.assertTrue(self.wait_for(lambda: not thread.is_alive(), 6.0),
                        "the last Done did not stop the app")


if __name__ == "__main__":
    unittest.main()
