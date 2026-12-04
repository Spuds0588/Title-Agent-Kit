#!/usr/bin/env python3
"""Register a recorder trace as a county's workflow.

Drop the `.json` the extension produced, run this, and the county moves from
`needs_recording` to `recorded` in `packs/mn/coverage.json` (and its adapter is
written into `packs/mn/rpa/adapters/`). Nothing here can promote a site to
`automated`: that requires `scripts/verify_live_adapters.py` against the live
portal.

    python3 scripts/ingest_recording.py --trace ~/Downloads/ramsey_tax.json
    python3 scripts/ingest_recording.py --trace trace.json --dry-run
    python3 scripts/ingest_recording.py --trace examples/synthetic.json --allow-synthetic

Every rejection names the field and what to do about it, because the person
running this is a title processor with a recorder, not a developer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RPA_DIR = os.path.join(ROOT, "packs", "mn", "rpa")
sys.path.insert(0, RPA_DIR)

COVERAGE = os.path.join("packs", "mn", "coverage.json")
COUNTIES = os.path.join("packs", "mn", "counties.json")
ADAPTER_DIR = os.path.join("packs", "mn", "rpa", "adapters")

ALLOWED_ACTIONS = {"navigate", "fill", "click", "clickFirst", "press", "wait", "waitFor",
                   "dismiss", "extract", "screenshot"}
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
SENSITIVE_LABEL = re.compile(
    r"(social security|\bssn\b|date of birth|\bdob\b|account (number|no)|loan (number|no))", re.I)
SUPPORTED_SCHEMA = 1


class TraceError(RuntimeError):
    """A trace that cannot be registered, with a message the owner can act on."""


def read_json(path: str, what: str):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise TraceError(f"{what} not found: {path}") from None
    except json.JSONDecodeError as error:
        raise TraceError(
            f"{what} is not valid JSON ({error.msg} at line {error.lineno}). "
            "Download the .json again from the recorder; do not edit it by hand.") from None


def host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def find_site(data: dict, host: str, allow_synthetic: bool = False) -> dict:
    candidates = list(data.get("sites") or []) + list(data.get("fixtures") or [])
    matches = [site for site in candidates if host_of(site.get("recorder_entry", "")) == host]
    if not matches:
        raise TraceError(
            f"no coverage entry has the host {host!r}. This trace is from a portal the kit "
            "does not track yet: add it to packs/mn/coverage.json (id, label, recorder_entry, "
            "landmark) and run this again.")
    site = matches[0]
    if site.get("synthetic") and not allow_synthetic:
        raise TraceError(
            f"{site['id']} is a synthetic test fixture, not a real portal. "
            "Pass --allow-synthetic if you are deliberately testing the pipeline.")
    return site


def validate_trace(trace, site: dict) -> None:
    """Reject anything the runner cannot replay or that should not be committed."""
    if not isinstance(trace, dict):
        raise TraceError("the trace is not a JSON object; export it from the recorder again")

    schema = trace.get("schema_version")
    if not isinstance(schema, int):
        raise TraceError("trace is missing 'schema_version'. Re-export from the recorder "
                         "(the current recorder writes schema_version 1).")
    if schema > SUPPORTED_SCHEMA:
        raise TraceError(f"trace schema_version {schema} is newer than this kit supports "
                         f"({SUPPORTED_SCHEMA}). Update the kit, or record with the bundled extension.")

    host = str(trace.get("portal_host") or "").strip().lower()
    if not host:
        raise TraceError("trace has no 'portal_host'. Re-export from the recorder while the "
                         "portal tab is open.")
    expected = host_of(site.get("recorder_entry", ""))
    if expected and host != expected:
        raise TraceError(
            f"trace is from {host!r} but {site['id']} expects {expected!r}. You recorded a "
            "different portal (or were redirected); use the entry URL in the recording guide.")

    steps = trace.get("steps")
    if not isinstance(steps, list) or not steps:
        raise TraceError("trace has no 'steps'. Click Start recording in the extension *before* "
                         "typing in the portal, then stop after the results appear.")
    for index, step in enumerate(steps):
        action = step.get("action") if isinstance(step, dict) else None
        if action not in ALLOWED_ACTIONS:
            raise TraceError(f"steps[{index}] has action {action!r}, which the runner cannot "
                             f"replay. Supported: {', '.join(sorted(ALLOWED_ACTIONS))}.")
        if action in {"fill", "click", "clickFirst", "waitFor", "press"} and not step.get("selector"):
            raise TraceError(f"steps[{index}] ({action}) has no selector. Re-record that click, "
                             "or add the selector by hand and re-run.")
    if not any(step.get("action") == "fill" for step in steps):
        raise TraceError("trace has no 'fill' step, so the search input was never recorded. "
                         "Start recording, type the landmark into the search box, then continue.")

    fields = trace.get("page_fields")
    if not isinstance(fields, list) or not fields:
        raise TraceError(
            "trace has no 'page_fields'. Stop the recorder while the *results* page is showing: "
            "the labels on that page are what the adapter extracts.")
    for index, pair in enumerate(fields):
        if not isinstance(pair, dict) or not str(pair.get("label", "")).strip():
            raise TraceError(f"page_fields[{index}] has no label. Re-record so the page's labels "
                             "are captured, or delete that entry.")
        value = str(pair.get("value", ""))
        if SSN.search(value):
            raise TraceError(
                f"page_fields[{index}] ({pair.get('label')!r}) contains what looks like a Social "
                "Security number. Delete the trace and re-record on a public landmark; never "
                "record a client file.")
        if SENSITIVE_LABEL.search(str(pair.get("label", ""))) and value.strip() != "[redacted]":
            raise TraceError(
                f"page_fields[{index}] is labelled {pair.get('label')!r} and carries a value. "
                "Re-record with the current extension (it redacts these) or remove that pair.")


def hashes(data) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


TAX_LABEL_HINT = re.compile(r"tax|value|market|valuation|parcel|\bpid\b|owner|address|assess", re.I)


def check_landing_page(trace: dict, site: dict) -> None:
    """Refuse a tax-site trace that stopped on a grid with nothing tax-like on it.

    Scott's portal has a Recorded Documents tab. A capture that clicks into it ends
    on deed rows (`Document Number`, `A1209269`) — real data, but not the valuation
    and tax page a tax adapter has to read. Ingesting that would write an adapter
    that quietly reports deed rows as tax fields, so it is refused here instead.
    """
    if "tax" not in str(site.get("kind") or "").lower():
        return
    labels = [str((pair or {}).get("label") or "").strip()
              for pair in trace.get("page_fields") or []]
    labels = [label for label in labels if label]
    if not labels or any(TAX_LABEL_HINT.search(label) for label in labels):
        return
    preview = ", ".join(repr(label[:32]) for label in labels[:5])
    raise TraceError(
        "this trace stopped on a page with no parcel/tax labels (" + preview + "). "
        "For a tax lookup, press Done on the parcel page with the value/tax section on "
        "screen; a documents list or search grid cannot seed a tax adapter.")


def ingest(trace_path: str, root: str = ROOT, dry_run: bool = False,
           allow_synthetic: bool = False, write_adapter: bool = True,
           force: bool = False) -> dict:
    import recording_converter as converter

    trace = read_json(trace_path, "trace")
    coverage_path = os.path.join(root, COVERAGE)
    data = read_json(coverage_path, "coverage data")
    site = find_site(data, str(trace.get("portal_host", "")).strip().lower(), allow_synthetic)
    if site.get("status") == "automated" and not force:
        raise TraceError(
            f"{site['id']} is already automated (verified {site.get('verified_utc')}). "
            "Re-ingesting would revoke that claim, so it is refused; pass --force if the "
            "portal really changed and the county must be re-recorded.")
    validate_trace(trace, site)
    check_landing_page(trace, site)

    adapter_id = (site.get("adapters") or [""])[0]
    if adapter_id.endswith(".json"):
        adapter_id = adapter_id[: -len(".json")]

    if not adapter_id:
        raise TraceError(f"{site['id']} has no adapter filename in packs/mn/coverage.json; add one "
                         "(for example 'ramsey_tax.json') and re-run.")

    trace_sha = hashes(trace)
    adapter_path = os.path.join(root, ADAPTER_DIR, f"{adapter_id}.json")
    recorded = site.get("recording") or {}
    if (not force and recorded.get("sha256") == trace_sha and site.get("status") == "recorded"
            and os.path.isfile(adapter_path)):
        # Re-ingesting the same recording must not undo a repaired adapter; the
        # pipeline calls this on every run.
        return {
            "site": site["id"],
            "site_label": site["label"],
            "county": site.get("county"),
            "previous_status": site.get("status"),
            "status": site.get("status"),
            "adapter": f"{ADAPTER_DIR.replace(os.sep, '/')}/{adapter_id}.json",
            "adapter_merged": True,
            "trace": trace_path,
            "labels": [],
            "unmapped_page_fields": [],
            "county_registry_updated": None,
            "dry_run": dry_run,
            "unchanged": True,
            "note": "this recording was already ingested; the adapter was left as it is",
        }

    try:
        adapter, report = converter.convert(trace, county=site.get("county"), adapter_id=adapter_id,
                                            entry_url=site.get("recorder_entry"))
    except converter.ConversionError as error:
        raise TraceError(f"this trace cannot become a workflow: {error}") from None
    if report["problems"]:
        raise TraceError("converted adapter is not valid: " + "; ".join(report["problems"]))

    existed = os.path.isfile(adapter_path)
    if existed:
        existing = read_json(adapter_path, "existing adapter")
        try:
            adapter = converter.merge(existing, adapter, force=False)
        except converter.ConversionError as error:
            raise TraceError(str(error)) from None

    trace_name = os.path.basename(trace_path)
    previous = site.get("status")
    site["status"] = "recorded"
    site["verified_utc"] = None
    site["recorded_utc"] = trace.get("recorded_utc") or "unknown"
    if previous == "automated" and not dry_run:
        # The old pass belonged to the old recording; dropping the evidence keeps
        # `validate.py` honest until the new adapter passes again.
        checks_path = os.path.join(root, "packs", "mn", "rpa", "live_checks.json")
        if os.path.isfile(checks_path):
            checks = read_json(checks_path, "live checks")
            if (checks.get("verification") or {}).pop(site["id"], None) is not None:
                with open(checks_path, "w", encoding="utf-8") as handle:
                    json.dump(checks, handle, indent=2)
                    handle.write("\n")
    site["recording"] = {"trace": trace_name, "sha256": hashes(trace)}
    note = (f"Recording ingested from {trace_name} on {site['recorded_utc']}; "
            "adapter written, live verification still required.")
    if note not in (site.get("ingested_notes") or []):
        site.setdefault("ingested_notes", []).append(note)
    # The generated coverage table reads `coverage.counties`, so the county row
    # has to move with the site or the page keeps advertising needs_recording.
    for county in data.get("counties") or []:
        if site.get("county") and county.get("name") == site["county"]:
            county["status"] = "recorded"

    county_updated = None
    counties_path = os.path.join(root, COUNTIES)
    counties = read_json(counties_path, "county registry")
    for county in counties.get("counties", []):
        if site.get("county") and county.get("name") == site["county"]:
            county["tier"] = "recipe_unverified"
            county["adapter"] = f"{adapter_id}.json"
            county["recorder"] = trace_name
            counties.setdefault("verification", {}).setdefault("recorded_sites", {})[site["id"]] = {
                "trace": trace_name, "recorded_utc": site["recorded_utc"]}
            county_updated = county["name"]
            break

    result = {
        "site": site["id"],
        "site_label": site["label"],
        "county": site.get("county"),
        "previous_status": previous,
        "status": "recorded",
        "adapter": f"{ADAPTER_DIR.replace(os.sep, '/')}/{adapter_id}.json",
        "adapter_merged": existed,
        "trace": trace_path,
        "labels": report["labels"],
        "unmapped_page_fields": [pair["label"] for pair in report["unmapped_page_fields"]],
        "county_registry_updated": county_updated,
        "dry_run": dry_run,
        "note": "recorded, not automated: run scripts/verify_live_adapters.py to promote it",
    }

    if dry_run:
        return result

    if write_adapter:
        os.makedirs(os.path.dirname(adapter_path) or ".", exist_ok=True)
        with open(adapter_path, "w", encoding="utf-8") as handle:
            json.dump(adapter, handle, indent=2)
            handle.write("\n")
    with open(coverage_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    with open(counties_path, "w", encoding="utf-8") as handle:
        json.dump(counties, handle, indent=2)
        handle.write("\n")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a recorder trace and register its county workflow.")
    parser.add_argument("--trace", required=True, help="the .json exported by the recorder")
    parser.add_argument("--root", default=ROOT)
    parser.add_argument("--dry-run", action="store_true", help="validate and report, change nothing")
    parser.add_argument("--allow-synthetic", action="store_true",
                        help="allow a fixture trace (tests and demos only)")
    parser.add_argument("--no-adapter", action="store_true", help="register the status without writing an adapter")
    parser.add_argument("--force", action="store_true",
                        help="re-ingest a county that is already automated (revokes its claim)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = ingest(args.trace, root=args.root, dry_run=args.dry_run,
                        allow_synthetic=args.allow_synthetic,
                        write_adapter=not args.no_adapter, force=args.force)
    except TraceError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print(f"site      {result['site']} ({result['county'] or 'statewide'})")
    print(f"status    {result['previous_status']} -> {result['status']}")
    print(f"adapter   {result['adapter']}" + (" (merged into existing)" if result["adapter_merged"] else ""))
    if result["labels"]:
        print("labels    " + ", ".join(f"{key}='{value}'" for key, value in result["labels"].items()))
    if result["unmapped_page_fields"]:
        print("unmapped  " + ", ".join(result["unmapped_page_fields"]))
    if result["county_registry_updated"]:
        print(f"registry  {result['county_registry_updated']} -> tier recipe_unverified")
    if result["dry_run"]:
        print("dry run   nothing written")
    print()
    print("next: python3 scripts/build_coverage.py && python3 scripts/validate.py")
    print("then: add a live_checks.json baseline and run scripts/verify_live_adapters.py to promote it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
