#!/usr/bin/env python3
"""Verify shipped adapters against the live portals, through the real runner.

The unit suite proves the engine works against a local mock. This proves the
*adapters* work: it shells out to `packs/mn/rpa/runner.py` exactly as a user or
skill would, against the live Minnesota portal, and compares the extracted
fields with the known-good values recorded in `packs/mn/rpa/live_checks.json`.

    python3 scripts/verify_live_adapters.py                 # headed, all checks
    python3 scripts/verify_live_adapters.py --only hennepin_tax
    python3 scripts/verify_live_adapters.py --headless --json
    python3 scripts/verify_live_adapters.py --artifacts /tmp/tak-live

Exit codes
    0  every required expectation matched
    1  an adapter ran but produced wrong or missing values (adapter bug)
    4  Stuck: the portal blocked us, was down, or no browser/network was available
    2  bad usage

Only adapters listed in `live_checks.json` are called. Counties marked
`recipe_unverified` in `counties.json` are deliberately never contacted: they
have no confirmed baseline, so a "pass" would be meaningless and a run would be
noise against government infrastructure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RPA_DIR = os.path.join(ROOT, "packs", "mn", "rpa")
CHECKS_PATH = os.path.join(RPA_DIR, "live_checks.json")
RUNNER = os.path.join(RPA_DIR, "runner.py")

sys.path.insert(0, RPA_DIR)

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_USAGE = 2
EXIT_STUCK = 4

BLOCK_HINTS = (
    "unavailable due to maintenance",
    "captcha",
    "access denied",
    "forbidden",
    "service unavailable",
    "too many requests",
    "session has expired",
    "page not found",
)

# Chrome's own error page, not the portal's: the connection never reached HTML we
# could select against. Reported separately so a reset is never described as a
# missing selector.
NETWORK_ERROR_HINTS = (
    "err_connection_reset",
    "err_connection_closed",
    "err_connection_refused",
    "err_timed_out",
    "err_name_not_resolved",
    "err_ssl_protocol_error",
    "this site can’t be reached",
    "this site can't be reached",
    "the connection was reset",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def normalize_money(value: str) -> str | None:
    """Pull the first dollar amount out of a portal string, as a decimal string."""
    if not value:
        return None
    match = re.search(r"\$?\s*([\d,]+(?:\.\d{1,2})?)", str(value))
    if not match:
        return None
    amount = match.group(1).replace(",", "")
    if "." not in amount:
        amount += ".00"
    whole, cents = amount.split(".")
    return f"{whole}.{cents.ljust(2, '0')[:2]}"


def only_digits(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", str(value or ""))


def compare(expectation: dict, actual) -> tuple[bool, str]:
    """Return (ok, human readable comparison)."""
    field = expectation["field"]
    mode = expectation.get("match", "equals")
    want = expectation.get("value", "")

    if mode == "absent":
        # Locks in "blank on the page means missing, not borrowed from the next
        # label". A field that should be empty must not come back filled.
        ok = actual in (None, "", [])
        return ok, (f"{field}: absent as expected" if ok
                    else f"{field}: unexpectedly present {str(actual)[:60]!r}")

    if actual is None or actual == "" or actual == []:
        return False, f"{field}: missing (expected {mode} {want!r})"

    text = str(actual)

    if mode == "equals":
        ok = text.strip().lower() == str(want).strip().lower()
        return ok, f"{field}: {text!r} {'==' if ok else '!='} {want!r}"

    if mode == "contains":
        ok = str(want).lower() in text.lower()
        return ok, f"{field}: {text[:90]!r} {'contains' if ok else 'does not contain'} {want!r}"

    if mode == "digits":
        ok = only_digits(text) == only_digits(str(want))
        return ok, f"{field}: {text!r} {'matches' if ok else 'does not match'} digits {want!r}"

    if mode == "money":
        got = normalize_money(text)
        ok = got is not None and got == normalize_money(f"${want}")
        return ok, f"{field}: {text[:60]!r} -> {got} {'==' if ok else '!='} {normalize_money(f'${want}')}"

    if mode == "money_any":
        got = normalize_money(text)
        ok = got is not None
        return ok, f"{field}: {text[:60]!r} -> {'a dollar amount' if ok else 'not a dollar amount'}"

    if mode == "regex":
        ok = re.search(str(want), text) is not None
        return ok, f"{field}: {text[:60]!r} {'matches' if ok else 'does not match'} /{want}/"

    return False, f"{field}: unknown match mode {mode!r}"


def load_checks() -> list[dict]:
    with open(CHECKS_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)["checks"]


def unverified_counties() -> set[str]:
    """County names whose adapters have no recording behind them yet."""
    path = os.path.join(ROOT, "packs", "mn", "counties.json")
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return {
        county["name"].lower()
        for county in data.get("counties", [])
        if county.get("tier") == "recipe_unverified"
    }


def recorded_adapters() -> set[str]:
    """Adapters that a real recording produced (status recorded or automated).

    `recipe_unverified` means "no recorded session yet". Once a site is recorded it
    keeps that tier name until promotion, but it now *does* have a baseline to
    verify against -- refusing it forever would make promotion impossible.
    """
    path = os.path.join(ROOT, "packs", "mn", "coverage.json")
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    ready = set()
    for site in data.get("sites") or []:
        if site.get("status") not in {"recorded", "automated"}:
            continue
        for name in site.get("adapters") or []:
            ready.add(name[:-5] if name.endswith(".json") else name)
    return ready


def detect_block(page_text: str) -> str | None:
    if not page_text:
        return None
    lowered = page_text.lower()
    for hint in BLOCK_HINTS:
        if hint in lowered:
            return hint
    return None


def detect_network_error(page_text: str) -> str | None:
    if not page_text:
        return None
    lowered = page_text.lower()
    for hint in NETWORK_ERROR_HINTS:
        if hint in lowered:
            return hint.upper()
    return None


def baseline_suggestion(check: dict, fields: dict, comparisons: list[dict]) -> list[dict]:
    """Expectation lines to paste into `live_checks.json` after a legitimate move.

    Used only for `data_drift`: the adapter read the page fine, the page simply
    says something new (a new tax year, a payment, a status change). Refreshing a
    baseline stays a deliberate human edit, so this returns text instead of
    rewriting the file.
    """
    failed = {item["field"] for item in comparisons if not item["ok"]}
    suggestion = []
    for expectation in check.get("expect") or []:
        if expectation["field"] not in failed:
            continue
        suggestion.append({
            "field": expectation["field"],
            "match": expectation.get("match", "equals"),
            "value": str(fields.get(expectation["field"]) or "")[:120],
        })
    return suggestion


def run_check(check: dict, args, artifacts_root: str | None) -> dict:
    """Run one adapter through the runner and grade it."""
    adapter_id = check["adapter"]
    adapter_path = os.path.join(RPA_DIR, "adapters", f"{adapter_id}.json")
    if not os.path.isfile(adapter_path):
        return {"id": check["id"], "status": "stuck",
                "reason": f"adapter file missing: packs/mn/rpa/adapters/{adapter_id}.json"}

    work_dir = tempfile.mkdtemp(prefix=f"tak-live-{adapter_id}-")
    order_dir = os.path.join(work_dir, "orders", check["id"])
    profile_dir = os.path.join(work_dir, "profile")
    port = free_port()

    command = [
        sys.executable, RUNNER,
        "--adapter", adapter_path,
        "--order-dir", order_dir,
        "--port", str(port),
        "--profile-dir", profile_dir,
        "--json",
        *check["args"],
    ]
    command.append("--headless" if args.headless else "--headed")

    started = utc_now()
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True,
            timeout=args.timeout, check=False, cwd=ROOT,
        )
    except subprocess.TimeoutExpired:
        return {"id": check["id"], "adapter": adapter_id, "status": "stuck",
                "reason": f"runner exceeded {args.timeout}s — treated as Stuck, not retried",
                "started_utc": started, "finished_utc": utc_now(), "command": command}

    raw = completed.stdout.strip()
    try:
        payload = json.loads(raw) if raw.startswith("{") else {}
    except json.JSONDecodeError:
        payload = {}

    outcome = (payload.get("results") or [{}])[0] if payload else {}
    result = {
        "id": check["id"],
        "adapter": adapter_id,
        "landmark": check.get("landmark"),
        "status": outcome.get("status", "error"),
        "runner_exit": completed.returncode,
        "url": outcome.get("url"),
        "started_utc": started,
        "finished_utc": utc_now(),
        "command": " ".join(command),
        "stderr_tail": (completed.stderr or "").strip().splitlines()[-4:],
    }

    page_text = outcome.get("page_text_excerpt") or ""
    blocked = detect_block(page_text) or detect_block(raw)
    if outcome.get("status") in ("stuck", "error") or completed.returncode == EXIT_STUCK:
        reason = outcome.get("error") or f"runner returned exit {completed.returncode} with no result"
        network = detect_network_error(page_text)
        if network:
            # The runner says "selector never appeared" because there was never a
            # document to select in. Say what actually happened.
            reason = f"portal refused the connection ({network}), so no page was ever served"
            if args.headless:
                reason += " — retry without --headless (this host resets headless connections)"
        if blocked:
            reason = f"portal page indicates a block ({blocked!r}): {reason}"
        result.update({"status": "stuck", "reason": reason,
                       "page_text_excerpt": page_text[:600]})
        return result

    fields = outcome.get("fields") or {}
    result["fields"] = fields
    result["missing_fields"] = outcome.get("missing_fields") or []
    if not fields:
        result.update({"status": "stuck",
                       "reason": "runner produced no extracted fields",
                       "page_text_excerpt": page_text[:600]})
        return result

    comparisons = []
    failures = []
    for expectation in check["expect"]:
        ok, message = compare(expectation, fields.get(expectation["field"]))
        comparisons.append({
            "field": expectation["field"],
            "ok": ok,
            "required": bool(expectation.get("required")),
            "message": message,
        })
        if not ok and expectation.get("required"):
            failures.append(message)

    result["comparisons"] = comparisons
    if failures:
        # Distinguish "adapter produced nothing/wrong fields" from "portal data moved".
        all_present = not result["missing_fields"]
        result["status"] = "data_drift" if all_present else "mismatch"
        result["reason"] = "; ".join(failures)
        if result["status"] == "data_drift":
            result["baseline_suggestion"] = baseline_suggestion(check, fields, comparisons)
    else:
        result["status"] = "pass"

    if artifacts_root:
        target = os.path.join(artifacts_root, check["id"])
        os.makedirs(target, exist_ok=True)
        produced = os.path.join(order_dir, "02_public_checks")
        if os.path.isdir(produced):
            for name in os.listdir(produced):
                shutil.copy2(os.path.join(produced, name), os.path.join(target, name))
        result["artifacts"] = target

    shutil.rmtree(work_dir, ignore_errors=True)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify shipped MN adapters against the live portals via the real runner.")
    parser.add_argument("--only", action="append", default=None,
                        help="check id to run (repeatable); default runs all")
    parser.add_argument("--headless", action="store_true",
                        help="run offscreen (default is a visible window)")
    parser.add_argument("--headed", action="store_true", help="visible window (default)")
    parser.add_argument("--artifacts", default=None,
                        help="directory to copy screenshots and result JSON into")
    parser.add_argument("--report", default=None, help="write the JSON report to this path")
    parser.add_argument("--json", action="store_true", help="print the report as JSON only")
    parser.add_argument("--timeout", type=int, default=120, help="per-check timeout in seconds")
    args = parser.parse_args(argv)

    try:
        from cdp import find_browser  # noqa: E402  (path set above)
    except Exception as error:  # noqa: BLE001
        print(f"STUCK: cannot import the CDP client ({error}).", file=sys.stderr)
        return EXIT_STUCK

    binary = find_browser()
    if not binary:
        print("STUCK: no Chrome/Edge binary found. Install Chrome or set browser.chosen_binary.",
              file=sys.stderr)
        return EXIT_STUCK

    checks = load_checks()
    if args.only:
        wanted = {name.lower() for name in args.only}
        checks = [check for check in checks if check["id"].lower() in wanted]
        if not checks:
            print(f"No checks matched {sorted(wanted)}. Available: "
                  f"{[c['id'] for c in load_checks()]}", file=sys.stderr)
            return EXIT_USAGE

    forbidden = unverified_counties()
    recorded = recorded_adapters()
    for check in checks:
        county = (check.get("county") or "").lower()
        if county and county in forbidden and check.get("adapter") not in recorded:
            print(f"refusing to verify {check['id']}: {county} has no recorded session yet, "
                  f"so a pass would be meaningless (record it first; see TODO.md)",
                  file=sys.stderr)
            return EXIT_USAGE

    results = []
    if not args.json:
        print(f"Title Agent Kit — live adapter verification ({utc_now()})")
        print(f"browser: {binary}")
        print(f"display: {os.environ.get('DISPLAY', '(none — headless)')}")
        print(f"adapters: {', '.join(check['id'] for check in checks)}")
        print()

    for index, check in enumerate(checks):
        if index:
            # Polite pacing between portals, same rule the runner follows.
            import time
            time.sleep(2.0)
        if not args.json:
            print(f"→ {check['id']} · {check.get('landmark', '')}")
        outcome = run_check(check, args, args.artifacts)
        results.append(outcome)
        if not args.json:
            icon = {"pass": "PASS", "data_drift": "DRIFT", "mismatch": "FAIL",
                    "stuck": "STUCK"}.get(outcome["status"], "ERROR")
            print(f"  [{icon}] {outcome.get('reason', 'all required expectations matched')}")
            for comparison in outcome.get("comparisons", []):
                marker = "ok" if comparison["ok"] else "!!"
                print(f"    {marker} {comparison['message']}")
            for line in outcome.get("stderr_tail", []):
                print(f"    runner: {line}")
            if outcome.get("baseline_suggestion"):
                print("    baseline moved — refresh packs/mn/rpa/live_checks.json with:")
                for item in outcome["baseline_suggestion"]:
                    print(f"      {json.dumps(item)}")
            print()

    passed = [r for r in results if r["status"] == "pass"]
    drifted = [r for r in results if r["status"] == "data_drift"]
    mismatched = [r for r in results if r["status"] == "mismatch"]
    stuck = [r for r in results if r["status"] == "stuck"]

    summary = {
        "checked_utc": utc_now(),
        "browser": binary,
        "display": os.environ.get("DISPLAY"),
        "counts": {"pass": len(passed), "data_drift": len(drifted),
                   "mismatch": len(mismatched), "stuck": len(stuck)},
        "results": results,
    }

    if not args.json:
        print(f"Summary: {len(passed)} passed, {len(drifted)} drifted, "
              f"{len(mismatched)} failed, {len(stuck)} stuck.")
        for outcome in stuck:
            print(f"  STUCK {outcome['id']}: {outcome.get('reason')}")
        for outcome in mismatched + drifted:
            print(f"  {outcome['status'].upper()} {outcome['id']}: {outcome.get('reason')}")

    if args.report:
        os.makedirs(os.path.dirname(args.report) or ".", exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
            handle.write("\n")
        if not args.json:
            print(f"report: {args.report}")

    if args.json:
        print(json.dumps(summary, indent=2))

    if stuck:
        return EXIT_STUCK
    if mismatched or drifted:
        return EXIT_MISMATCH
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
