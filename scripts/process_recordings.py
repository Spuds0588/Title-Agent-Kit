#!/usr/bin/env python3
"""Finish every saved recording in one command: ingest -> baseline -> verify -> promote.

    python3 scripts/process_recordings.py                 # every county with a saved trace
    python3 scripts/process_recordings.py --only anoka_tax
    python3 scripts/process_recordings.py --dry-run --json
    python3 scripts/process_recordings.py --force         # re-process an automated site

A county is waiting when `recordings/` holds a usable trace for it (result fields,
one fill, one click) and the site is not already `automated`. For each waiting
county this runs the whole chain, in order, and stops that county at the first
thing that is not a pass:

1. **ingest**   `scripts/ingest_recording.py` merges the recipe into the adapter
                and sets the site to `recorded`.
2. **baseline** one live read through `packs/mn/rpa/runner.py`; the `live_checks`
                entry is written from the labels the adapter actually declares.
                An existing baseline is reused, never overwritten.
3. **verify**   `scripts/verify_live_adapters.py --only <adapter>` runs the shipped
                adapter against the portal and grades it against that baseline.
4. **promote**  `scripts/promote_coverage.py` turns a passing report into
                `automated` plus the `verification.<site>` evidence, and refuses
                anything else.
5. **coverage** the page, `COVERAGE.md` and the recording guide are regenerated
                (promote does this too; it is re-run so a promotion is never left
                half-rendered).

Re-running is safe: automated sites are skipped without `--force`, an existing
baseline is left alone, and a failing verify leaves the site at `recorded` with
the verifier's own reason instead of inventing progress.

Exit codes: 0 all processed sites are automated (or nothing was waiting),
1 a site failed at some step, 2 usage/refused, 3 nothing waiting, 4 Stuck
(portal blocked or down; not retried here).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORDINGS = os.path.join("recordings")
COVERAGE = os.path.join("packs", "mn", "coverage.json")
CHECKS = os.path.join("packs", "mn", "rpa", "live_checks.json")
ADAPTERS = os.path.join("packs", "mn", "rpa", "adapters")
RUNNER = os.path.join("packs", "mn", "rpa", "runner.py")
INGEST = os.path.join("scripts", "ingest_recording.py")
VERIFY = os.path.join("scripts", "verify_live_adapters.py")
PROMOTE = os.path.join("scripts", "promote_coverage.py")
BUILD = os.path.join("scripts", "build_coverage.py")

REQUIRED_LABELS = {"parcel_id", "property_address", "owner_name", "tax_year"}
# Same rule ingest enforces: a tax adapter needs a page with something tax-like on it.
TAX_LABEL_HINT = re.compile(r"tax|value|market|valuation|parcel|\bpid\b|owner|address|assess", re.I)
EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_EMPTY, EXIT_STUCK = 0, 1, 2, 3, 4


# ------------------------------------------------------------------ small helpers


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load(path: str):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def save(path: str, payload) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def host_of(url: str | None) -> str:
    """Host of a URL, or of a bare host such as a trace's `portal_host`."""
    from urllib.parse import urlparse

    text = str(url or "").strip()
    if text and "://" not in text:
        text = "//" + text
    try:
        return (urlparse(text).hostname or "").lower()
    except ValueError:
        return ""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ------------------------------------------------------------------ trace reading


def usable(trace: dict) -> bool:
    """A trace that can seed an adapter: result fields, a fill and a click."""
    steps = trace.get("steps") or []
    return (len(trace.get("page_fields") or []) > 0
            and any(step.get("action") == "fill" for step in steps)
            and any(step.get("action") == "click" for step in steps))


def finished_utc(trace: dict, path: str) -> str:
    for key in ("finished_utc", "saved_utc", "started_utc", "created_utc"):
        if trace.get(key):
            return str(trace[key])
    return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def reads_as_address(step: dict) -> str:
    """'number' or 'street' for a fill that is part of an address search."""
    blob = " ".join(str(step.get(key) or "") for key in
                    ("note", "selector", "el_id", "name")).lower()
    if re.search(r"address\s*(no|num|number|#)|house\s*(no|num|number)", blob):
        return "number"
    # No left word boundary: Scott's field is `#piStreet` (pi+street).
    if re.search(r"street", blob):
        return "street"
    return ""


def address_from_trace(trace: dict) -> str:
    """Rebuild the address the owner searched from the recorded fills.

    Anoka records `#inpNumber = 2100` and `#inpStreet = 3RD`; the runner wants
    `--address "2100 3RD"` and derives the house number and street from it.
    """
    number, street, full = "", "", ""
    for step in trace.get("steps") or []:
        if step.get("action") != "fill":
            continue
        value = str(step.get("value") or "").strip()
        if not value:
            continue
        role = reads_as_address(step)
        if role == "number" and not number:
            number = value
        elif role == "street" and not street:
            street = value
        elif not role and not full and re.search(r"address|situs|location", " ".join(
                str(step.get(key) or "") for key in ("note", "selector", "el_id", "name")).lower()):
            full = value
    if number and street:
        return f"{number} {street}".strip()
    if full:
        return full
    # A single search box (Esri widgets: "Address or Parcel ID") records no
    # address-labelled field, but the result page prints the address it found.
    for pair in trace.get("page_fields") or []:
        label = str((pair or {}).get("label") or "").lower()
        value = str((pair or {}).get("value") or "").strip()
        if value and re.search(r"property address|site address|situs|location address", label):
            return value
    return f"{number} {street}".strip()


def landing_page_problem(trace: dict, site: dict) -> str:
    """Why this trace cannot seed this site's adapter, or "".

    A Scott capture that clicked into Recorded Documents stops on deed rows; it is a
    usable trace in general, just not for a tax site.
    """
    if "tax" not in str(site.get("kind") or "").lower():
        return ""
    labels = [str((pair or {}).get("label") or "").strip()
              for pair in trace.get("page_fields") or []]
    labels = [label for label in labels if label]
    if not labels or any(TAX_LABEL_HINT.search(label) for label in labels):
        return ""
    return ("landing page has no parcel/tax labels (" + ", ".join(labels[:3]) +
            ") — re-record from the parcel page")


def parcel_from_trace(trace: dict) -> str:
    """The parcel/PIN the owner looked up, from the captured page or the steps."""
    for pair in trace.get("page_fields") or []:
        label = str((pair or {}).get("label") or "")
        value = str((pair or {}).get("value") or "").strip()
        if not re.search(r"parcel|property\s*id|\bpid\b|\bpin\b|\bparid\b", label, re.I):
            continue
        # GCS prints the id inline (`PARID: 275500460`) beside another cell, so the
        # id is in the label and the paired cell holds unrelated text.
        inline = re.search(r"([0-9][0-9A-Za-z.\-]{4,})", label)
        if inline:
            return inline.group(1)
        if value:
            return value
    for step in trace.get("steps") or []:
        value = str(step.get("value") or "").strip()
        # A parcel menu whose value is the record's URL carries the id in `pin=`.
        query = re.search(r"[?&](?:pin|pid|parcel[^=&]*)=([0-9A-Za-z.\-]+)", value, re.I)
        if query:
            return query.group(1)
    for step in trace.get("steps") or []:
        value = str(step.get("value") or "").strip()
        if step.get("action") == "fill" and re.fullmatch(r"[0-9][0-9\-\. ]{6,}", value):
            return value
    return ""


def entity_from_trace(trace: dict) -> str:
    for step in trace.get("steps") or []:
        if step.get("action") == "fill" and len(str(step.get("value") or "").strip()) > 2:
            return str(step["value"]).strip()
    return ""


def adapter_args(adapter: dict, trace: dict) -> list[str]:
    """Runner arguments for one live read, derived from the trace itself.

    A recipe may need more than one: Scott's address search fills the house
    number and street, then the parcel id picks the record page.
    """
    # `url` too: a menu whose value is a deep link becomes a navigate step.
    values = " ".join(str(step.get(key) or "") for step in adapter.get("steps") or []
                      for key in ("value", "url"))
    args: list[str] = []
    if "{{parcel_id" in values:
        parcel = parcel_from_trace(trace)
        if parcel:
            args += ["--parcel", parcel]
    if "{{entity}}" in values:
        entity = entity_from_trace(trace)
        if entity:
            args += ["--entity", entity]
    if any(marker in values for marker in ("{{address}}", "{{house_number}}", "{{street")):
        address = address_from_trace(trace)
        if address:
            args += ["--address", address]
    return args


# ------------------------------------------------------------------ planning


def plan(root: str, only: list[str] | None = None, force: bool = False,
         refresh_baseline: bool = False) -> dict:
    """Which counties are waiting, and why the others are not."""
    coverage = load(os.path.join(root, COVERAGE))
    sites = {site["id"]: site for site in coverage.get("sites") or []}
    entries = []
    folder = os.path.join(root, RECORDINGS)
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            trace = load(path)
        except (OSError, json.JSONDecodeError):
            entries.append({"file": name, "path": path, "site_id": None,
                            "why": "unreadable trace"})
            continue
        entries.append({
            "file": name, "path": path, "site_id": trace.get("site_id"),
            "trace": trace, "finished": finished_utc(trace, path),
            "why": "" if usable(trace) else "not usable (needs result fields, a fill and a click)",
        })

    newest: dict[str, dict] = {}
    for entry in entries:
        site_id = entry.get("site_id")
        if not site_id or entry.get("why"):
            continue
        if site_id not in newest or entry["finished"] > newest[site_id]["finished"]:
            newest[site_id] = entry

    jobs, skipped, unreadable = [], [], []
    for entry in entries:
        if entry.get("why"):
            (unreadable if not entry.get("site_id") else skipped).append(entry)
            continue
        site_id = entry["site_id"]
        if newest.get(site_id, {}).get("file") != entry["file"]:
            skipped.append({**entry, "why": f"superseded by {newest[site_id]['file']}"})
    for site_id, entry in sorted(newest.items()):
        if only and site_id not in only:
            continue
        site = sites.get(site_id)
        if not site:
            skipped.append({**entry, "why": "site is not in packs/mn/coverage.json"})
            continue
        expected = host_of(site.get("recorder_entry"))
        seen = host_of((entry["trace"] or {}).get("portal_host")
                       or (entry["trace"] or {}).get("url"))
        if expected and seen and expected != seen:
            skipped.append({**entry, "why": f"trace host {seen} != portal {expected}"})
            continue
        if site.get("status") == "automated" and not (force or refresh_baseline):
            skipped.append({**entry, "why": f"already automated (verified {site.get('verified_utc')})"})
            continue
        problem = landing_page_problem(entry["trace"], site)
        if problem:
            skipped.append({**entry, "why": problem})
            continue
        adapter = (site.get("adapters") or [site_id])[0]
        adapter_id = adapter[:-5] if adapter.endswith(".json") else adapter
        jobs.append({"site_id": site_id, "site": site, "entry": entry, "adapter_id": adapter_id,
                     "force": bool(force and site.get("status") == "automated"),
                     "refresh_baseline": bool(refresh_baseline),
                     # Re-reading a live baseline is not a reason to rewrite an adapter
                     # that already passed; that is what --force is for.
                     "skip_ingest": bool(refresh_baseline and not force
                                         and site.get("status") == "automated")})
    return {"jobs": jobs, "skipped": skipped, "unreadable": unreadable}


# ------------------------------------------------------------------ live steps


def live_read(adapter_path: str, args: list[str], headless: bool, timeout: int) -> dict:
    """One polite live read through the real runner (one lookup, one window)."""
    work = tempfile.mkdtemp(prefix="tak-baseline-")
    command = [sys.executable, RUNNER, "--adapter", adapter_path,
               "--order-dir", os.path.join(work, "order"),
               "--port", str(free_port()), "--profile-dir", os.path.join(work, "profile"),
               "--json", *args, "--headless" if headless else "--headed"]
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=timeout, check=False, cwd=ROOT)
    except subprocess.TimeoutExpired:
        return {"status": "stuck", "reason": f"runner exceeded {timeout}s", "fields": {}}
    raw = (completed.stdout or "").strip()
    payload = {}
    if raw.startswith("{"):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {}
    outcome = (payload.get("results") or [{}])[0] if payload else {}
    fields = outcome.get("fields") or {}
    missing = outcome.get("missing_fields") or []
    status = outcome.get("status") or ("stuck" if completed.returncode else "error")
    # The runner says ok / partial / error; a usable read is "ok" with values.
    if status in ("ok", "pass"):
        status = "pass" if any(value not in (None, "", []) for value in fields.values()) else "partial"
    reason = outcome.get("error") or ""
    if missing:
        reason = f"missing fields: {', '.join(str(name) for name in missing[:6])}"
    return {
        "status": status,
        "reason": reason or ((completed.stderr or "").strip().splitlines() or [""])[-1],
        "fields": fields,
        "url": outcome.get("url"),
        "missing": missing,
    }


def baseline_from_fields(adapter: dict, fields: dict, site: dict, args: list[str],
                         trace_file: str) -> dict | None:
    """The `live_checks` entry, built only from labels the adapter declares.

    Values come from the read that just happened, so this is a snapshot, not a
    guess: the verifier re-reads the portal and compares against it.
    """
    extract = adapter.get("extract") or {}
    labels = list(extract.get("labels") or {}) or list(extract.get("fields") or {})
    # A labeled_lines page can also declare a `tables` sub-spec (Washington's
    # payment history); those fields are read live too, so they belong here.
    for field in (extract.get("tables") or {}).get("fields") or {}:
        if field not in labels:
            labels.append(field)
    expect = []
    for label in labels:
        value = fields.get(label)
        if value in (None, "", []):
            continue
        if label == "parcel_id":
            expect.append({"field": label, "match": "digits",
                           "value": re.sub(r"[^0-9A-Za-z]", "", str(value)), "required": True})
            continue
        expect.append({
            "field": label,
            "match": "contains",
            "value": str(value)[:60],
            "required": label in REQUIRED_LABELS,
        })
    if not expect:
        return None
    return {
        "id": adapter.get("id") or site["id"],
        "adapter": adapter.get("id") or site["id"],
        "county": site.get("county"),
        "args": args,
        "landmark": site.get("landmark"),
        "why": (f"Baseline captured from a live read of {host_of(site.get('recorder_entry'))} "
                f"on {utc_now()} immediately after ingesting {trace_file}; it lists only the "
                f"labels this adapter declares, so a later read must still return them."),
        "expect": expect,
    }


def run_script(command: list[str], timeout: int) -> tuple[int, str, str]:
    completed = subprocess.run(command, capture_output=True, text=True,
                               timeout=timeout, check=False, cwd=ROOT)
    return completed.returncode, completed.stdout, completed.stderr


def ingest_trace(path: str, dry_run: bool, force: bool = False) -> tuple[int, dict | str]:
    command = [sys.executable, INGEST, "--trace", path, "--json"]
    if dry_run:
        command.append("--dry-run")
    if force:
        command.append("--force")
    code, out, err = run_script(command, 120)
    if code != 0:
        return code, (err or out).strip()[-400:]
    try:
        return code, json.loads(out)
    except json.JSONDecodeError:
        return code, out.strip()[-400:]


def verify_adapter(adapter_id: str, report: str, headless: bool, timeout: int) -> tuple[int, dict]:
    command = [sys.executable, VERIFY, "--only", adapter_id, "--report", report, "--json"]
    command.append("--headless" if headless else "--headed")
    code, out, err = run_script(command, timeout + 60)
    payload = {}
    if os.path.isfile(report):
        try:
            payload = load(report)
        except json.JSONDecodeError:
            payload = {}
    if not payload and out.strip().startswith("{"):
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            payload = {}
    if not payload:
        payload = {"reason": (err or out).strip()[-400:]}
    return code, payload


def promote(report: str) -> tuple[int, dict | str]:
    code, out, err = run_script([sys.executable, PROMOTE, "--report", report, "--json"], 180)
    if code != 0:
        return code, (err or out).strip()[-400:]
    try:
        return code, json.loads(out)
    except json.JSONDecodeError:
        return code, out.strip()[-400:]


def rebuild_coverage() -> tuple[int, str]:
    code, out, err = run_script([sys.executable, BUILD], 120)
    return code, (err or out).strip()[-300:]


# ------------------------------------------------------------------ the chain


def process_job(job: dict, root: str, *, dry_run: bool = False, headless: bool = True,
                timeout: int = 150, deps=None) -> dict:
    """Run ingest -> baseline -> verify -> promote -> coverage for one county."""
    deps = deps or {"ingest": ingest_trace, "read": live_read, "verify": verify_adapter,
                    "promote": promote, "rebuild": rebuild_coverage}
    site_id = job["site_id"]
    site = job["site"]
    entry = job["entry"]
    result = {"site": site_id, "trace": entry["file"], "steps": [], "status": "failed",
              "reason": "", "promoted": False}

    def step(name: str, ok: bool, detail: str) -> bool:
        result["steps"].append({"step": name, "ok": ok, "detail": detail})
        if not ok:
            result["reason"] = f"{name}: {detail}"
        return ok

    if job.get("skip_ingest"):
        step("ingest", True, "kept the verified adapter; refreshing the baseline only")
    else:
        ingest_code, ingest_result = deps["ingest"](entry["path"], dry_run, job.get("force", False))
        if not step("ingest", ingest_code == 0,
                    (f"{ingest_result.get('previous_status')} -> {ingest_result.get('status')}"
                     f"; adapter {ingest_result.get('adapter')}")
                    if isinstance(ingest_result, dict) else str(ingest_result)):
            return result

    adapter_path = os.path.join(root, ADAPTERS, f"{job['adapter_id']}.json")
    if not os.path.isfile(adapter_path):
        step("adapter", False, f"{adapter_path} missing after ingest")
        return result
    adapter = load(adapter_path)
    args = adapter_args(adapter, entry["trace"])
    if not args:
        step("baseline", False, "could not derive the search argument from the trace "
                               "(no parcel, address or entity fill)")
        return result

    checks_path = os.path.join(root, CHECKS)
    checks_doc = load(checks_path)
    previous_checks = None
    known = {str(check.get("id")): check for check in checks_doc.get("checks") or []}

    def rollback() -> None:
        """A baseline is only kept when the adapter then passes against it."""
        if previous_checks is not None:
            save(checks_path, previous_checks)
    if job.get("refresh_baseline") and job["adapter_id"] in known:
        # A repaired extraction changes what the page should say (Washington's
        # newest payment row), so the old snapshot has to be re-read, not reused.
        previous_checks = json.loads(json.dumps(checks_doc))
        checks_doc["checks"] = [check for check in checks_doc.get("checks") or []
                                if str(check.get("id")) != job["adapter_id"]]
        save(checks_path, checks_doc)
        known.pop(job["adapter_id"], None)
        step("baseline", True, "refreshing the existing live_checks entry")
    if job["adapter_id"] in known:
        step("baseline", True, "reusing the existing live_checks entry")
    else:
        if dry_run:
            step("baseline", True, f"would read the portal once with {args}")
            result["status"] = "planned"
            return result
        read = deps["read"](adapter_path, args, headless, timeout)
        if read.get("status") != "pass" or not read.get("fields"):
            step("baseline", False, f"live read did not produce fields ({read.get('status')}: "
                                    f"{read.get('reason')})")
            result["status"] = "stuck"
            return result
        entry_check = baseline_from_fields(adapter, read["fields"], site, args, entry["file"])
        if not entry_check:
            step("baseline", False, "the live read returned none of the adapter's labels")
            result["status"] = "stuck"
            return result
        if previous_checks is None:
            previous_checks = json.loads(json.dumps(checks_doc))
        checks_doc.setdefault("checks", []).append(entry_check)
        save(checks_path, checks_doc)
        step("baseline", True,
             f"{len(entry_check['expect'])} expectation(s) from a live read: "
             f"{', '.join(item['field'] for item in entry_check['expect'])}")
    if dry_run:
        step("verify", True, "would verify against the baseline")
        result["status"] = "planned"
        return result

    report = os.path.join(tempfile.mkdtemp(prefix="tak-verify-"), f"{site_id}.json")
    verify_code, verify_report = deps["verify"](job["adapter_id"], report, headless, timeout)
    outcome = (verify_report.get("results") or [{}])[0] if isinstance(verify_report, dict) else {}
    if outcome.get("status") != "pass":
        step("verify", False, f"{outcome.get('status') or verify_code}: "
                              f"{outcome.get('reason') or verify_report.get('reason') or 'no report'}")
        result["status"] = "stuck" if outcome.get("status") == "stuck" else "failed"
        rollback()
        return result
    step("verify", True, "pass")

    promote_code, promote_result = deps["promote"](report)
    if promote_code != 0 or not isinstance(promote_result, dict):
        step("promote", False, str(promote_result))
        rollback()
        return result
    promoted = site_id in (promote_result.get("promoted") or []) + \
        (promote_result.get("refreshed") or [])
    step("promote", promoted, "recorded -> automated" if promoted
         else f"report did not promote: {promote_result}")
    if not promoted:
        rollback()
        return result

    rebuild_code, rebuild_detail = deps["rebuild"]()
    step("coverage", rebuild_code == 0, rebuild_detail or "regenerated")
    if rebuild_code != 0:
        return result
    result["status"] = "automated"
    result["promoted"] = True
    return result


def run(only: list[str] | None = None, root: str = ROOT, force: bool = False,
        dry_run: bool = False, headless: bool = True, timeout: int = 150,
        deps=None, refresh_baseline: bool = False) -> dict:
    plan_doc = plan(root, only=only, force=force, refresh_baseline=refresh_baseline)
    results = []
    for job in plan_doc["jobs"]:
        results.append(process_job(job, root, dry_run=dry_run, headless=headless,
                                   timeout=timeout, deps=deps))
        # Politeness between counties: one portal at a time, never back to back.
        if len(results) > 1 and not dry_run:
            time.sleep(2.0)
    codes = {result["status"] for result in results}
    if not results:
        code = EXIT_EMPTY
    elif "stuck" in codes:
        code = EXIT_STUCK
    elif codes <= {"automated", "planned"}:
        code = EXIT_OK
    else:
        code = EXIT_FAILED
    return {**plan_doc, "results": results, "code": code, "dry_run": dry_run}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingest, baseline, verify, promote and rebuild coverage for saved recordings.")
    parser.add_argument("--only", action="append", default=None,
                        help="site id to process (repeatable); default every waiting county")
    parser.add_argument("--root", default=ROOT)
    parser.add_argument("--force", action="store_true",
                        help="re-process a site that is already automated")
    parser.add_argument("--refresh-baseline", action="store_true",
                        help="re-read the portal and replace the live_checks entry")
    parser.add_argument("--dry-run", action="store_true", help="report the plan, change nothing")
    parser.add_argument("--headless", action="store_true",
                        help="run the live reads offscreen (MNSOS refuses this)")
    parser.add_argument("--headed", action="store_true", help="visible browser (default)")
    parser.add_argument("--timeout", type=int, default=150, help="per live read, seconds")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    outcome = run(only=[name.lower() for name in args.only] if args.only else None,
                  root=args.root, force=args.force, dry_run=args.dry_run,
                  headless=args.headless and not args.headed, timeout=args.timeout,
                  refresh_baseline=args.refresh_baseline)

    if args.json:
        print(json.dumps(outcome, indent=2))
        return outcome["code"]

    if not outcome["jobs"]:
        print("nothing waiting: no usable recording for a county that is not already automated.")
    for result in outcome["results"]:
        print(f"{result['site']} · {result['trace']}")
        for item in result["steps"]:
            print(f"  [{'ok' if item['ok'] else '!!'}] {item['step']}: {item['detail']}")
        print(f"  => {result['status']}" + (f" ({result['reason']})" if result["reason"] else ""))
    for entry in outcome["skipped"]:
        print(f"skipped {entry.get('file')}: {entry.get('why')}")
    for entry in outcome["unreadable"]:
        print(f"ignored {entry.get('file')}: {entry.get('why')}")
    print()
    if outcome["dry_run"] and outcome["results"]:
        print("dry run: nothing written. Re-run without --dry-run to process it.")
    elif outcome["code"] == EXIT_OK:
        print("done: every waiting county is automated. Run validate.py before committing.")
    elif outcome["code"] == EXIT_EMPTY:
        print("nothing to do. Save a recording in the browser and run this again.")
    return outcome["code"]


if __name__ == "__main__":
    raise SystemExit(main())
