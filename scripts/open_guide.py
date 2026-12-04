#!/usr/bin/env python3
"""Open a headed Chrome with the recorder installed and a portal ready to record.

The guide side panel walks the owner through one portal at a time; this script is
what puts that browser on screen. It uses the kit's dedicated profile directory
(never the owner's daily profile), loads `extension/` unpacked, and verifies that
the extension actually loaded before claiming success — branded Chrome builds
ignore `--load-extension` unless the disabling switch is turned off, so a silent
failure here would waste the owner's time.

    python3 scripts/open_guide.py                    # first portal needing a recording
    python3 scripts/open_guide.py --site mnsos_entities
    python3 scripts/open_guide.py --site ramsey_tax --profile browser-profile

Exit codes: 0 opened and extension verified, 3 browser started but the extension
did not load (manual load instructions printed), 2 usage or environment error.
Nothing here touches a portal: it opens one URL and stops.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTENSION = os.path.join(ROOT, "extension")
WALKTHROUGHS = os.path.join(EXTENSION, "walkthroughs.json")
DEFAULT_PROFILE = os.path.join(ROOT, "browser-profile")


def extension_id(path: str) -> str:
    """Chrome's unpacked-extension id: sha256 of the absolute path, mapped to a-p."""
    digest = hashlib.sha256(os.path.abspath(path).encode("utf-8")).hexdigest()[:32]
    return "".join(chr(ord("a") + int(char, 16)) for char in digest)


def find_browser(explicit: str | None) -> str | None:
    for candidate in (explicit, "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if not candidate:
            continue
        found = candidate if os.path.isabs(candidate) else shutil.which(candidate)
        if found:
            return found
    return None


def load_sites() -> list[dict]:
    with open(WALKTHROUGHS, "r", encoding="utf-8") as handle:
        return json.load(handle).get("sites") or []


def pick_site(sites: list[dict], wanted: str | None) -> dict:
    if wanted:
        for site in sites:
            if site["id"] == wanted:
                return site
        raise SystemExit(f"ERROR: no site {wanted!r} in extension/walkthroughs.json")
    for status in ("needs_recording", "recorded"):
        for site in sites:
            if site["status"] == status:
                return site
    return sites[0]


def extension_loaded(port: int, ext_id: str, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as response:
                targets = json.loads(response.read().decode("utf-8"))
            if any(ext_id in (target.get("url") or "") for target in targets):
                return True
        except Exception:  # noqa: BLE001 - browser not up yet
            pass
        time.sleep(0.5)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", help="site id from packs/mn/coverage.json")
    parser.add_argument("--profile", default=DEFAULT_PROFILE, help="dedicated Chrome profile directory")
    parser.add_argument("--port", type=int, default=9223, help="DevTools port (runner.py uses 9222)")
    parser.add_argument("--binary", help="path to Chrome/Edge")
    parser.add_argument("--no-launch", action="store_true", help="print the command and the plan only")
    args = parser.parse_args(argv)

    if not os.path.isfile(WALKTHROUGHS):
        print("ERROR: extension/walkthroughs.json is missing — run python3 scripts/build_coverage.py",
              file=sys.stderr)
        return 2

    site = pick_site(load_sites(), args.site)
    ext_id = extension_id(EXTENSION)
    guide_url = f"chrome-extension://{ext_id}/guide.html"
    entry = site.get("entry_url") or "about:blank"

    browser = find_browser(args.binary)
    print(f"site:      {site['id']} ({site['status']})")
    print(f"landmark:  {site.get('landmark') or '—'}")
    print(f"entry:     {entry}")
    print(f"extension: {EXTENSION} (id {ext_id})")
    print(f"guide:     {guide_url}")
    if not browser:
        print("ERROR: no Chrome/Chromium found; pass --binary", file=sys.stderr)
        return 2
    print(f"browser:   {browser}")

    command = [
        browser,
        f"--user-data-dir={args.profile}",
        f"--load-extension={EXTENSION}",
        # Branded Chrome 137+ ignores --load-extension unless this switch is disabled.
        "--disable-features=DisableLoadExtensionCommandLineSwitch",
        f"--remote-debugging-port={args.port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1400,960",
        entry,
    ]
    if args.no_launch:
        print("\n" + " ".join(command))
        return 0

    os.makedirs(args.profile, exist_ok=True)
    process = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    print(f"pid:       {process.pid}")

    if not extension_loaded(args.port, ext_id):
        print(
            "\nWARNING: the browser started but the recorder extension did not load.\n"
            "Load it once by hand, then reopen the guide:\n"
            "  1. go to chrome://extensions\n"
            "  2. turn on Developer mode\n"
            "  3. Load unpacked -> " + EXTENSION + "\n"
            "  4. open the toolbar icon -> Guide sidebar (or " + guide_url + ")\n",
            file=sys.stderr,
        )
        return 3

    print("extension loaded: yes")
    # Put the guide on screen immediately; the real side panel needs one click.
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{args.port}/json/new?{urllib.parse.quote(guide_url, safe='')}",
            method="PUT",
        )
        urllib.request.urlopen(request, timeout=5).read()
        print("guide tab:  opened")
    except Exception as error:  # noqa: BLE001 - the panel still works without the tab
        print(f"guide tab:  not opened ({error})")
    print("\nNext, in that window:")
    print("  1. click the Title Agent Kit Recorder toolbar icon")
    print("  2. click 'Guide sidebar' (or right-click the page -> Side panel)")
    if site.get("steps"):
        print(f"  3. follow the {len(site['steps'])} steps the panel lists, using the landmark above")
    print("  4. Start recording in the panel, do the steps, Stop on the results page")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
