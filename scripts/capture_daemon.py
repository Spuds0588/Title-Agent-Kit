#!/usr/bin/env python3
"""Desktop capture app for one public-records lookup, with no browser extension.

The recorder used to be a Chrome extension: install it, click the icon, hope the
content script attached. This is the replacement. It launches a visible Chrome on the
portal, injects `recorder/recorder.js` into every page through the DevTools Protocol,
and that script docks the portal's instructions beside the page — one window, no
second app to find.

Recording starts by itself when the app opens. The owner takes the steps, presses
**Done** in the docked panel, and the trace is written, Chrome is closed and the app
exits. A trace with no result fields is refused (and recording continues) so a search
page can never be saved as a lookup.

    python3 scripts/capture_daemon.py            # opens the app UI and a portal
    python3 scripts/capture_daemon.py --list     # portal ids
    python3 scripts/capture_daemon.py --site mnsos_entities --port 8766

What the owner does: read the steps on the left, do them in the Chrome window, click
**Done**. The trace is written to `recordings/<site>-<utc>.json` in the same shape
`scripts/ingest_recording.py` already accepts, and the app says where it went.

The app is local only: it binds 127.0.0.1, talks to Chrome on 127.0.0.1, and writes
files in this kit. Nothing is uploaded, and no portal credential is ever entered.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packs", "mn", "rpa"))
from cdp import WebSocket  # noqa: E402 - kit-local, stdlib only

WALKTHROUGHS = os.path.join(ROOT, "extension", "walkthroughs.json")
RECORDER_JS = os.path.join(ROOT, "recorder", "recorder.js")
UI = os.path.join(ROOT, "recorder", "index.html")
RECORDINGS = os.path.join(ROOT, "recordings")
DEFAULT_PROFILE = os.path.join(ROOT, "browser-profile")
CHROME_PORT = 9224


# ---------------------------------------------------------------- browser plumbing


def load_sites() -> list[dict]:
    with open(WALKTHROUGHS, "r", encoding="utf-8") as handle:
        return (json.load(handle) or {}).get("sites") or []


def pick_site(sites: list[dict], wanted: str | None) -> dict:
    if wanted:
        for site in sites:
            if site["id"] == wanted:
                return site
        raise SystemExit(f"ERROR: unknown site {wanted!r}; try --list")
    for status in ("needs_recording", "recorded"):
        for site in sites:
            if site["status"] == status:
                return site
    return sites[0]


def queue_sites(sites: list[dict], wanted: list[str] | None) -> list[dict]:
    """The portals to record, in the order the owner asked for them.

    One recording per portal, back to back: `--queue dakota_tax,carver_tax`. Without
    `--queue` this is the single next portal that still needs a recording.
    """
    if not wanted:
        pending = [site for site in sites if site.get("status") == "needs_recording"]
        return pending[:1] or [pick_site(sites, None)]
    queue: list[dict] = []
    seen: set[str] = set()
    for entry in wanted:
        for name in str(entry).split(","):
            name = name.strip()
            if not name or name in seen:
                continue
            queue.append(pick_site(sites, name))
            seen.add(name)
    return queue or [pick_site(sites, None)]


PANEL_KEYS = ("id", "label", "county", "status", "landmark", "entry_url", "steps", "notes")


def site_snapshot(site: dict, queue: dict | None = None) -> dict:
    snapshot = {key: site.get(key) for key in PANEL_KEYS}
    if queue:
        snapshot["queue"] = queue
    return snapshot


def site_prefix(site: dict, queue: dict | None = None) -> str:
    """`window.__TAK_SITE` for the docked panel, injected above the recorder itself."""
    return ("window.__TAK_SITE = "
            + json.dumps(site_snapshot(site, queue), ensure_ascii=False) + ";\n")


def close_browser(port: int) -> None:
    """Ask a Chrome we did not spawn (an earlier run's) to close itself over CDP."""
    try:
        version = http_json(f"http://127.0.0.1:{port}/json/version", timeout=3)
        parsed = urllib.parse.urlparse(version["webSocketDebuggerUrl"])
        socket = WebSocket(parsed.hostname, parsed.port, parsed.path, timeout=5)
        socket.send(json.dumps({"id": 1, "method": "Browser.close"}))
        socket.close()
    except Exception:  # noqa: BLE001 - already closed, or closing anyway
        pass


def find_browser(explicit: str | None = None) -> str | None:
    for candidate in (explicit, os.environ.get("TAK_BROWSER"),
                      "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if not candidate:
            continue
        found = candidate if os.path.isabs(candidate) else shutil.which(candidate)
        if found:
            return found
    return None


def http_json(url: str, method: str = "GET", body: dict | None = None, timeout: float = 10.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", "replace")
    return json.loads(raw) if raw.strip().startswith(("{", "[")) else raw


class Page:
    """One page target on the recorder's Chrome, spoken to over CDP."""

    def __init__(self, port: int, target: dict):
        self.port = port
        self.target = target
        parsed = urllib.parse.urlparse(target["webSocketDebuggerUrl"])
        self.ws = WebSocket(parsed.hostname, parsed.port, parsed.path, timeout=25)
        self.counter = 0

    def call(self, method: str, params: dict | None = None) -> dict:
        self.counter += 1
        self.ws.send(json.dumps({"id": self.counter, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == self.counter:
                return message

    def evaluate(self, expression: str):
        reply = self.call("Runtime.evaluate", {
            "expression": expression, "awaitPromise": True, "returnByValue": True,
        })
        result = reply.get("result", {})
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"].get("exception", {})
            raise RuntimeError(detail.get("description") or result["exceptionDetails"].get("text"))
        return result.get("result", {}).get("value")

    def install_recorder(self, source: str) -> None:
        self.call("Page.addScriptToEvaluateOnNewDocument", {"source": source})
        self.evaluate("(function(){ " + source + " })()")

    def navigate(self, url: str) -> None:
        self.call("Page.navigate", {"url": url})

    def close(self) -> None:
        self.ws.close()


def page_target(port: int, host: str | None = None) -> dict | None:
    try:
        targets = http_json(f"http://127.0.0.1:{port}/json/list")
    except Exception:  # noqa: BLE001 - browser not up yet
        return None
    pages = [t for t in targets if t.get("type") == "page"]
    if host:
        matching = [t for t in pages if host in (t.get("url") or "")]
        if matching:
            return matching[0]
    return pages[0] if pages else None


# ---------------------------------------------------------------- recipe building


def selector_key(event: dict) -> str:
    return event.get("selector") or ""


def build_recipe(site: dict, events: list[dict], pages: list[dict], fields: list[dict],
                 finished_utc: str) -> dict:
    """Turn raw events into the recipe shape ingest_recording.py consumes."""
    steps: list[dict] = []
    last_fill: dict[str, int] = {}
    for event in events:
        kind = event.get("type")
        if kind in ("input", "change"):
            selector = selector_key(event)
            if not selector or event.get("value") in (None, ""):
                continue
            step = {"action": "fill", "selector": selector, "value": event.get("value")}
            if event.get("label"):
                step["note"] = "field: " + event["label"]
            # Typing fires many input events; keep the last value per field, in place.
            if selector in last_fill:
                steps[last_fill[selector]] = step
            else:
                last_fill[selector] = len(steps)
                steps.append(step)
        elif kind == "click":
            selector = selector_key(event)
            if not selector:
                continue
            step = {"action": "click", "selector": selector}
            if event.get("text"):
                step["note"] = event["text"][:80]
            steps.append(step)
        # `submit` events are skipped on purpose: the click that submits the form is
        # already recorded, and a click on the <form> itself cannot be replayed.

    web_pages = [p for p in pages if re.match(r"^https?://", p.get("url") or "")]
    host = urllib.parse.urlparse(web_pages[0]["url"]).hostname if web_pages else ""
    prefix = re.sub(r"^www\d*\.", "", host or "").split(".")[0]
    recipe_id = (re.sub(r"[^a-z0-9]+", "_", prefix).strip("_") or "unrecorded") + "_tax"

    return {
        "schema_version": 1,
        "id": recipe_id,
        "portal_host": host,
        "recorded_utc": finished_utc,
        "recorded_by": "title-agent-kit-recorder-app/0.1.0",
        "verified_utc": None,
        "verification_evidence": None,
        "target_kind": "parcel",
        "start_url": site.get("entry_url") or (web_pages[0]["url"] if web_pages else ""),
        "site_id": site.get("id"),
        "steps": steps,
        "extract": {
            "strategy": "labeled_lines",
            "labels": {},
            "note": "Filled in from the captured result fields; map each field to the "
                    "label printed next to its value. No guessing.",
        },
        "pages": web_pages,
        "page_fields": fields[:250],
        "captured_fields": [
            {"label": e.get("label", ""), "selector": e.get("selector", ""),
             "value": e.get("value", ""), "name": e.get("name", ""), "id": e.get("el_id", "")}
            for e in events if e.get("type") in ("input", "change")
        ],
    }


def write_recipe(recipe: dict, directory: str = RECORDINGS) -> str:
    os.makedirs(directory, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"{recipe.get('site_id') or recipe['id']}-{stamp}.json"
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(recipe, handle, indent=2)
        handle.write("\n")
    return path


def write_batch(saved: list[dict], directory: str = RECORDINGS) -> str:
    """The batch hand-off: one line per portal, ready for the pipeline.

    Saved beside the traces so the owner (and the review step) can see exactly what
    a session produced without opening five files.
    """
    os.makedirs(directory, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(directory, f"batch-{stamp}.json")
    payload = {
        "schema_version": 1,
        "saved_utc": stamp,
        "recordings": saved,
        "next_step": "python3 scripts/process_recordings.py",
        "note": "Each portal in this batch was saved as its own trace. Run the pipeline "
                "once to ingest, baseline, verify and promote every county in it.",
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    return path


def page_targets(port: int) -> list[dict]:
    try:
        return [t for t in http_json(f"http://127.0.0.1:{port}/json/list")
                if t.get("type") == "page"]
    except Exception:  # noqa: BLE001 - browser not up yet
        return []


def close_tab(port: int, target_id: str) -> None:
    """Leave one window for the next portal instead of a pile of county tabs."""
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{target_id}",
                               timeout=3).read()
    except Exception:  # noqa: BLE001 - already gone
        pass


# ---------------------------------------------------------------- the app session


class Session:
    """Holds the browser and the in-progress capture. One lookup at a time.

    `queue` is the rest of a batch: when the owner presses Done the trace is saved,
    the saved county's tabs close and the same window opens the next portal as a
    fresh recording. Every county gets its own trace.
    """

    def __init__(self, site: dict, profile: str = DEFAULT_PROFILE, port: int = CHROME_PORT,
                 headless: bool = False, browser: str | None = None, ui_port: int = 8766,
                 queue: list[dict] | None = None):
        self.sites = [site] + list(queue or [])
        self.index = 0
        self.site = site
        self.saved: list[dict] = []
        self.batch_path: str | None = None
        self.profile = profile
        self.port = port
        self.ui_port = ui_port
        self.headless = headless
        self.browser = find_browser(browser)
        self.process: subprocess.Popen | None = None
        # One persistent page connection: `addScriptToEvaluateOnNewDocument` lives on
        # the CDP session, so closing the socket drops the recorder for every later page.
        self._page: Page | None = None
        self.events: list[dict] = []
        self.pages: list[dict] = []
        self.fields: list[dict] = []
        self.recording = False
        self.started_utc: str | None = None
        self.finished_utc: str | None = None
        self.saved_path: str | None = None
        self.last_error: str | None = None

    # -- browser ------------------------------------------------------
    def browser_up(self) -> bool:
        try:
            http_json(f"http://127.0.0.1:{self.port}/json/version", timeout=2)
            return True
        except Exception:  # noqa: BLE001
            return False

    def launch(self) -> None:
        if self.browser_up():
            return
        if not self.browser:
            raise RuntimeError("No Chrome/Edge found; install Chrome or set TAK_BROWSER.")
        os.makedirs(self.profile, exist_ok=True)
        args = [
            self.browser,
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,OptimizationHints",
            "--window-size=1200,900",
            "about:blank",
        ]
        if self.headless:
            args.insert(1, "--headless=new")
        self.process = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
        deadline = time.time() + 25
        while time.time() < deadline and not self.browser_up():
            time.sleep(0.25)
        if not self.browser_up():
            raise RuntimeError("Chrome did not open its debugging port")

    def _target(self) -> dict | None:
        """The tab the owner is on: a tab that just opened wins over the old one.

        Scott's tax detail opens from a dropdown option in a new tab. Staying pinned
        to the entry host recorded the results grid and lost the tax page entirely.
        """
        try:
            targets = [t for t in http_json(f"http://127.0.0.1:{self.port}/json/list")
                       if t.get("type") == "page"]
        except Exception:  # noqa: BLE001 - browser not up yet
            return None
        if not targets:
            return None
        seen = getattr(self, "_seen_targets", set())
        unseen = [t for t in targets if t.get("id") not in seen]
        if unseen:
            return unseen[-1]
        current = self._page.target.get("id") if self._page else None
        for target in targets:
            if target.get("id") == current:
                return target
        return targets[-1]

    def attach(self, target: dict) -> Page:
        """Speak to one page target, with this site's panel data registered."""
        self._seen_targets = getattr(self, "_seen_targets", set()) | {target.get("id")}
        if self._page and self._page.target.get("id") == target.get("id"):
            return self._page
        if self._page:
            self._page.close()
        page = Page(self.port, target)
        source = self.page_script()
        # Without Page.enable the registration is accepted but never runs on navigation
        # (observed on Chrome 158), which silently loses every recorded step.
        page.call("Page.enable")
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": source})
        self._page = page
        return page

    def page(self) -> Page:
        target = self._target()
        if not target:
            raise RuntimeError("No page to record. Open the portal first.")
        return self.attach(target)

    def _drop_page(self) -> None:
        if self._page:
            try:
                self._page.close()
            except Exception:  # noqa: BLE001 - already gone
                pass
        self._page = None

    # -- capture ------------------------------------------------------
    def page_script(self) -> str:
        """What every page gets: the site's panel data, then the recorder.

        Same injection for both, because the docked panel reads `window.__TAK_SITE` and a
        fetch from the portal to the daemon would race the first paint.
        """
        with open(RECORDER_JS, "r", encoding="utf-8") as handle:
            return ("window.__TAK_DAEMON = " + json.dumps(f"http://127.0.0.1:{self.ui_port}") + ";\n"
                    + site_prefix(self.site, self.queue_position()) + handle.read())

    def queue_position(self) -> dict | None:
        """`{index, total}` for the panel badge, or None for a single-portal session."""
        if len(self.sites) < 2:
            return None
        return {"index": self.index + 1, "total": len(self.sites)}

    def start(self, url: str | None = None) -> dict:
        self.launch()
        page = self.page()
        source = self.page_script()
        try:
            # The current document predates this session's init script; install now too.
            page.evaluate("(function(){ " + source + " })()")
            target_url = url or self.site.get("entry_url")
            if target_url:
                # Always reload: a reused window still runs the previous session's
                # injected script, so its panel would show the old landmark and no
                # reserved space. Navigation is what re-runs the init script.
                page.navigate(target_url)
        except Exception:
            self._drop_page()
            raise
        self.events = []
        self.pages = []
        self.fields = []
        self.saved_path = None
        self.last_error = None
        self.recording = True
        self.started_utc = utc_now()
        self.finished_utc = None
        return self.status()

    def _drain(self) -> None:
        """Pull the recorder's queued events out of the attached page."""
        page = self._page
        if page is None:
            return
        try:
            state = page.evaluate("window.__TAK_RECORDER__ ? window.__TAK_STATE() : null")
            if not state:
                page.evaluate("(function(){ " + self.page_script() + " })()")
                state = page.evaluate("window.__TAK_RECORDER__ ? window.__TAK_STATE() : null")
            if state:
                events = page.evaluate("window.__TAK_DRAIN ? window.__TAK_DRAIN() : []") or []
                self.events.extend(events)
                if not self.pages or self.pages[-1].get("url") != state.get("url"):
                    self.pages.append({"url": state.get("url"), "title": state.get("title"),
                                       "captured_utc": utc_now()})
                self.last_error = None
        except Exception as error:  # noqa: BLE001 - a page mid-navigation is normal
            self.last_error = str(error)
            self._drop_page()

    def poll(self) -> dict:
        """Drain new events and follow a tab the owner just opened."""
        if not self.recording:
            return self.status()
        # Drain the page they were on first: the click that opened the popup lives there.
        self._drain()
        try:
            self.page()
            self._drain()
        except Exception as error:  # noqa: BLE001
            self.last_error = str(error)
            self._drop_page()
        return self.status()

    def finish_request(self) -> dict | None:
        """Read a Done that the panel wrote on the page, without the page reaching us.

        The panel's own fetch is refused by the browser often enough to matter: a
        local-network permission prompt, a site's connect-src policy, or the mixed
        content rule on an https portal. MCRO saved nothing that way, and the owner
        saw a dead Done button. The page can always set a flag and the daemon can
        always read it over the debug port, so Done no longer depends on the fetch.
        """
        page = self._page
        if page is None:
            return None
        try:
            report = page.evaluate("(window.__TAK_FINISH || null)")
        except Exception:  # noqa: BLE001 - a page mid-navigation is normal
            return None
        if not isinstance(report, dict):
            return None
        try:
            page.evaluate("window.__TAK_FINISH = null")
        except Exception:  # noqa: BLE001
            pass
        return report

    def note(self, text: str) -> None:
        """Show a line in the panel when the panel cannot hear our HTTP answer."""
        page = self._page
        if page is None:
            return
        try:
            page.evaluate("window.__TAK_NOTE = " + json.dumps(text))
        except Exception:  # noqa: BLE001
            pass

    def done(self, report: dict | None = None) -> dict:
        """Save the recording from the tab whose Done button was pressed.

        `report` comes from the panel itself: the page it is on and the fields it can
        see. On a portal that opens side tabs (Dakota's tax-statement PDF, Scott's
        datalet) the daemon may be attached to a different tab than the one the owner
        is reading, and capturing the attached tab read an empty PDF four times in a
        row. The panel's own page is the one that counts.
        """
        report = report or {}
        if not self.recording and self.saved_path:
            # The panel's fetch and the page flag can both arrive; save once.
            return {**self.status(), "already": True}
        self.poll()
        page = self.page()
        try:
            page.evaluate("window.__TAK_FINISH = null")
        except Exception:  # noqa: BLE001 - mid-navigation pages are normal
            pass
        reported = report.get("fields")
        try:
            if isinstance(reported, list) and reported:
                self.fields = reported
            else:
                self.fields = page.evaluate("window.__TAK_CAPTURE ? window.__TAK_CAPTURE() : []") or []
            state = page.evaluate("window.__TAK_RECORDER__ ? window.__TAK_STATE() : null") or {}
        except Exception as error:  # noqa: BLE001
            self.last_error = str(error)
            state = {}
        landed_url = report.get("url") or state.get("url")
        landed_title = report.get("title") or state.get("title")
        if landed_url and (not self.pages or self.pages[-1].get("url") != landed_url):
            self.pages.append({"url": landed_url, "title": landed_title,
                               "captured_utc": utc_now()})
        if not self.fields:
            # A trace taken on the search page cannot seed an adapter. Keep recording so
            # the owner can walk on to the parcel page and press Done again.
            self.last_error = ("No result fields on this tab — press Done on the page that "
                               "shows the record (the results or detail page), not the search form.")
            return {**self.status(), "error": self.last_error}
        self.recording = False
        self.finished_utc = utc_now()
        recipe = build_recipe(self.site, self.events, self.pages, self.fields, self.finished_utc)
        self.saved_path = write_recipe(recipe)
        self.saved.append({
            "site": self.site.get("id"),
            "label": self.site.get("label"),
            "file": os.path.basename(self.saved_path),
            "path": self.saved_path,
            "steps": len(recipe["steps"]),
            "fields": len(self.fields),
            "finished_utc": self.finished_utc,
        })
        next_site = self.sites[self.index + 1] if self.index + 1 < len(self.sites) else None
        state = {**self.status(), "recipe": recipe, "path": self.saved_path,
                 "fields": len(self.fields), "steps": len(recipe["steps"])}
        if next_site:
            return {**state, "next": next_site.get("label") or next_site.get("id"),
                    "next_id": next_site.get("id")}
        if len(self.sites) > 1:
            # The batch is done: one file that says which traces are waiting.
            self.batch_path = write_batch(self.saved)
        return {**state, "complete": True, "batch_path": self.batch_path}

    def advance(self) -> dict:
        """Open the next queued portal in the same window as a fresh recording."""
        if self.recording or self.index + 1 >= len(self.sites):
            return self.status()
        targets = page_targets(self.port)
        keep = self._page.target.get("id") if self._page else None
        home = next((t for t in targets if t.get("id") == keep), None)
        if home is None and targets:
            home = targets[0]
        self._drop_page()
        for target in targets:
            if home is None or target.get("id") != home.get("id"):
                close_tab(self.port, target.get("id"))
        self.index += 1
        self.site = self.sites[self.index]
        self.events, self.pages, self.fields = [], [], []
        self.saved_path = None
        self.last_error = None
        self.started_utc = utc_now()
        self.finished_utc = None
        self._seen_targets = {home.get("id")} if home else set()
        page = self.attach(home) if home else self.page()
        try:
            # The panel data on the page in front of the owner is the previous
            # county's; this document gets the new one until the navigation lands.
            page.evaluate("(function(){ " + self.page_script() + " })()")
            if self.site.get("entry_url"):
                page.navigate(self.site["entry_url"])
        except Exception:
            self._drop_page()
            raise
        self.recording = True
        return self.status()

    def cancel(self) -> dict:
        self.recording = False
        self.events = []
        self.pages = []
        self.fields = []
        self.saved_path = None
        self.last_error = None
        self.started_utc = None
        self.finished_utc = None
        return self.status()

    def status(self) -> dict:
        return {
            "site": self.site.get("id"),
            "queue": self.queue_position(),
            "saved": list(self.saved),
            "batch_path": self.batch_path,
            "complete": bool(self.saved) and not self.recording
            and self.index + 1 >= len(self.sites),
            "label": self.site.get("label"),
            "county": self.site.get("county"),
            "entry_url": self.site.get("entry_url"),
            "landmark": self.site.get("landmark"),
            "notes": self.site.get("notes"),
            "steps": self.site.get("steps") or [],
            "status": self.site.get("status"),
            "recording": self.recording,
            "events": len(self.events),
            "pages": len(self.pages),
            "fields": len(self.fields),
            "saved_path": self.saved_path,
            "error": self.last_error,
            "started_utc": self.started_utc,
        }

    def shutdown(self) -> None:
        """Close the recorder's window; the app is done once the trace is on disk."""
        self._drop_page()
        process, self.process = self.process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except Exception:  # noqa: BLE001 - it is going away either way
                process.kill()
        elif self.browser_up():
            # This recording reused Chrome from an earlier run, so it has no child PID.
            close_browser(self.port)


def host_of(url: str | None) -> str | None:
    if not url:
        return None
    return urllib.parse.urlparse(url).hostname


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- web UI


# Module-level so every request thread sees the same session; storing it on the
# handler instance loses it between requests (each request is a new instance).
SESSION: Session | None = None
SITES: list[dict] = []
SESSION_LOCK = threading.Lock()
SERVER: ThreadingHTTPServer | None = None
APP_ALIVE = threading.Event()


def start_advance(delay: float = 1.2) -> None:
    """Answer Done, then move the window on to the next queued portal.

    The pause lets the panel read its "saved" answer before the navigation throws
    the page (and the panel) away.
    """
    def run() -> None:
        time.sleep(delay)
        global SESSION
        with SESSION_LOCK:
            session = SESSION
        if not session:
            return
        try:
            with SESSION_LOCK:
                state = session.advance()
            position = state.get("queue") or {}
            print(f"recording: {state.get('site')} "
                  f"({position.get('index')} of {position.get('total')})", flush=True)
        except Exception as error:  # noqa: BLE001 - report, keep the app up
            print(f"ERROR: could not open the next portal: {error}", file=sys.stderr, flush=True)

    threading.Thread(target=run, daemon=True).start()


def finish_recording(report: dict | None = None, source: str = "/done") -> dict:
    """One save path for both ways a Done arrives: the panel's fetch and the page flag."""
    with SESSION_LOCK:
        session = SESSION
    if session is None:
        return {"error": "not started"}
    with SESSION_LOCK:
        state = session.done(report)
    Handler._log(source, state)
    note = getattr(session, "note", None)
    if state.get("error"):
        # The panel may never see this answer: the page's own request can be blocked.
        if callable(note):
            note(state["error"])
        return state
    if callable(note):
        note("")
    if state.get("already"):
        return state
    if state.get("next"):
        # Saved for this county; open the next portal in the same window.
        start_advance()
    else:
        # Last one: close the window and quit.
        stop_app()
    return state


def watch_page(interval: float = 1.5) -> None:
    """Drain the page and take a Done the panel's fetch could not deliver.

    Nothing on the page drives this: the daemon polls the tab it is recording, so a
    portal that refuses the panel's requests still records and still saves.
    """
    while APP_ALIVE.wait(interval):
        with SESSION_LOCK:
            session = SESSION
        if session is None or not session.recording:
            continue
        report = session.finish_request()
        if report is not None:
            finish_recording(report, source="/done (page)")
            continue
        try:
            with SESSION_LOCK:
                if SESSION is session:
                    session.poll()
        except Exception as error:  # noqa: BLE001 - keep watching
            print(f"poll: {error}", file=sys.stderr, flush=True)


def watch_browser(interval: float = 3.0) -> None:
    """Quit when the recording window is gone; never bring it back.

    Two failures came from the other rule. The window used to be reopened when it
    disappeared, so closing it restarted the portal on every close, and the reopened
    tab lost the steps the owner had already taken (they live in the tab's
    sessionStorage). With no window there is no panel to press Done in, so the app
    quits and says why; the traces already saved stay on disk.
    """
    while APP_ALIVE.wait(interval):
        with SESSION_LOCK:
            session = SESSION
        if session is None:
            continue
        check = getattr(session, "browser_up", None)
        if not callable(check) or check():
            continue
        site = session.site.get("id")
        print(f"watchdog: the {site} window is closed; quitting "
              "(nothing more can be recorded; saved traces stay on disk)", flush=True)
        stop_app(delay=0.0)
        return


def stop_app(delay: float = 0.6) -> None:
    """Close the portal window and quit once the saved (or discarded) trace is answered.

    The delay lets the panel's fetch read its response before the socket and the
    browser go away; otherwise the panel shows a network error after a good save.
    """
    def run() -> None:
        time.sleep(delay)
        global SESSION
        with SESSION_LOCK:
            session, SESSION = SESSION, None
        if session:
            try:
                if session.saved:
                    print(f"saved {len(session.saved)} recording(s)"
                          + (f": {session.batch_path}" if session.batch_path else ""), flush=True)
                session.shutdown()
            except Exception as error:  # noqa: BLE001 - the app must still quit
                # Closing the browser must never be the reason the window stays open.
                print(f"ERROR: closing the recorder failed: {error}", file=sys.stderr, flush=True)
        APP_ALIVE.clear()
        if SERVER:
            SERVER.shutdown()

    threading.Thread(target=run, daemon=True).start()


class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):  # quiet: this is a local app
        return

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # The docked panel is a script on the county's own origin posting here.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802 - http.server API
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json(self, payload: dict, code: int = 200) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"), "application/json")

    @staticmethod
    def _log(path: str, state: dict | None = None, code: int = 200) -> None:
        """One line per state change: a session that ends without a trace can be read back."""
        state = state or {}
        print(f"request {path} {code}: site={state.get('site')}"
              f" recording={state.get('recording')} fields={state.get('fields') or 0}"
              f" saved={len(state.get('saved') or [])}"
              f" next={state.get('next') or '-'}"
              f" error={(state.get('error') or '-')[:80]}", flush=True)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            with open(UI, "rb") as handle:
                self._send(200, handle.read(), "text/html; charset=utf-8")
            return
        if path == "/status":
            self._json(SESSION.status() if SESSION else {})
            return
        if path == "/sites":
            # The panel shows the per-site steps and the landmark *before* Start,
            # so they have to travel with the site list, not only with /status.
            self._json({"sites": [
                {k: site.get(k) for k in ("id", "label", "county", "status", "landmark",
                                          "entry_url", "steps", "notes")}
                for site in SITES
            ]})
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        path = urllib.parse.urlparse(self.path).path
        global SESSION
        try:
            if path == "/start":
                site = pick_site(SITES, body.get("site"))
                with SESSION_LOCK:
                    SESSION = Session(site)
                    state = SESSION.start(url=body.get("url"))
                self._log(path, state)
                self._json(state)
                return
            if path == "/poll":
                if not SESSION:
                    self._json({"error": "not started"}, 409)
                    return
                with SESSION_LOCK:
                    self._json(SESSION.poll())
                return
            if path == "/done":
                if not SESSION:
                    self._json({"error": "not started"}, 409)
                    return
                state = finish_recording(body)
                self._json(state, 200 if not state.get("error") else 409)
                return
            if path == "/cancel":
                if not SESSION:
                    self._json({"error": "not started"}, 409)
                    return
                with SESSION_LOCK:
                    state = SESSION.cancel()
                self._log(path, state)
                self._json(state)
                stop_app()
                return
            if path == "/shutdown":
                self._json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
        except Exception as error:  # noqa: BLE001 - report to the UI, do not crash the app
            print(f"request {path} failed: {error}", file=sys.stderr, flush=True)
            self._json({"error": str(error)}, 500)
            return
        self._json({"error": "not found"}, 404)


def serve(port: int, sites: list[dict], open_browser: bool = False,
          start_sites: list[dict] | None = None, start_url: str | None = None,
          profile: str = DEFAULT_PROFILE, chrome_port: int = CHROME_PORT) -> None:
    global SITES, SERVER, SESSION
    SITES = sites
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as error:
        print(f"ERROR: port {port} is already in use — the recorder is probably already open at "
              f"http://127.0.0.1:{port}/ ({error})", file=sys.stderr, flush=True)
        raise SystemExit(3)
    server.daemon_threads = True
    SERVER = server
    APP_ALIVE.set()
    threading.Thread(target=watch_browser, daemon=True).start()
    threading.Thread(target=watch_page, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print(f"recorder app: {url}", flush=True)
    queue = list(start_sites or [])
    if queue:
        # No Start button: opening the app opens the portal and begins recording.
        def boot() -> None:
            global SESSION
            try:
                with SESSION_LOCK:
                    SESSION = Session(queue[0], profile=profile, port=chrome_port,
                                      ui_port=port, queue=queue[1:])
                    SESSION.start(url=start_url)
                print(f"recording: {queue[0].get('id')} (auto-started)", flush=True)
                if len(queue) > 1:
                    print("queue: " + " -> ".join(str(site.get("id")) for site in queue),
                          flush=True)
            except Exception as error:  # noqa: BLE001 - report, keep the app up for /status
                print(f"ERROR: could not start the recording: {error}", file=sys.stderr, flush=True)

        threading.Thread(target=boot, daemon=True).start()
    if open_browser and os.environ.get("TAK_NO_OPEN") != "1":
        opener = find_browser()
        if opener:
            subprocess.Popen([opener, "--new-window", "--app=" + url],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Desktop capture app for portal recordings")
    parser.add_argument("--site", help="site id to record first (see --list)")
    parser.add_argument("--queue", action="append", default=None,
                        help="site id(s) to record after --site, in order; repeat or "
                             "comma-separate (--queue dakota_tax,carver_tax)")
    parser.add_argument("--port", type=int, default=8766, help="local UI port")
    parser.add_argument("--chrome-port", type=int, default=CHROME_PORT)
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument("--url", help="open this page instead of the portal entry (tests/mocks)")
    parser.add_argument("--panel", action="store_true",
                        help="also open the status page in its own window (diagnostics only)")
    parser.add_argument("--no-open", action="store_true",
                        help="kept for the desktop shell: the panel docks inside the portal")
    parser.add_argument("--list", action="store_true", help="list portal ids and exit")
    args = parser.parse_args(argv)

    sites = load_sites()
    if args.list:
        for site in sites:
            print(f"{site['id']:18} {site['status']:16} {site.get('landmark') or ''}")
        return 0

    if not os.path.isfile(UI) or not os.path.isfile(RECORDER_JS):
        print("ERROR: recorder/index.html or recorder/recorder.js is missing", file=sys.stderr)
        return 2
    if not find_browser():
        print("ERROR: Chrome/Chromium not found (set TAK_BROWSER)", file=sys.stderr)
        return 2

    wanted = ([args.site] if args.site else []) + list(args.queue or [])
    serve(args.port, sites, open_browser=bool(args.panel),
          start_sites=queue_sites(sites, wanted), start_url=args.url,
          profile=args.profile, chrome_port=args.chrome_port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
