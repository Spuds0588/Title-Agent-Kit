#!/usr/bin/env python3
"""Promote a recorded site to `automated` from a real live-verifier run.

`automated` is a claim, so it is granted by evidence, not by editing a status:

    python3 scripts/verify_live_adapters.py --json --report /tmp/live.json
    python3 scripts/promote_coverage.py --report /tmp/live.json

The promotion step reads the verifier report, requires a **passing** result for
every adapter the site declares, checks the run really came from that site's portal
(host), that the landmark was actually read (extracted fields) and that every label
the adapter extracts came back, then writes a baseline entry into
`packs/mn/rpa/live_checks.json` under `verification.<site>` and flips the site to
`automated`. It then regenerates the page and docs so the claim appears everywhere
at once.

A failing, stale or mismatched run never promotes. For a site that is already
`automated`, a failing run **demotes** it back to `recorded` and clears its
`verified_utc`: the claim is revocable by the same tooling that granted it.

Exit codes: 0 promoted/refreshed/demoted, 2 refused (data file untouched), 3 usage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COVERAGE = os.path.join("packs", "mn", "coverage.json")
CHECKS = os.path.join("packs", "mn", "rpa", "live_checks.json")
ADAPTER_DIR = os.path.join("packs", "mn", "rpa", "adapters")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


class PromotionError(RuntimeError):
    """A run that cannot support the claim, with the reason a human can act on."""


def load(path: str, what: str):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise PromotionError(f"{what} not found: {path}") from None
    except json.JSONDecodeError as error:
        raise PromotionError(f"{what} is not valid JSON ({error.msg} at line {error.lineno})") from None


def utc(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def host_of(url: str) -> str:
    try:
        return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def adapter_ids(site: dict) -> list[str]:
    return [name[: -len(".json")] if name.endswith(".json") else name
            for name in site.get("adapters") or []]


def site_results(site: dict, results: dict) -> dict:
    return {adapter: results[adapter] for adapter in adapter_ids(site) if adapter in results}


def adapter_labels(root: str, adapter: str) -> tuple[set[str], set[str]]:
    """(fields the adapter extracts, fields the baseline expects to be absent).

    `labeled_lines` adapters name their fields in `extract.labels`; the table-based
    ones (`labeled_table`) name them in `extract.fields`. Both are fields the live
    run must return, so promotion accepts either shape.
    """
    path = os.path.join(root, ADAPTER_DIR, f"{adapter}.json")
    data = load(path, f"adapter {adapter}")
    extract = data.get("extract") or {}
    labels = set(extract.get("labels") or {}) | set(extract.get("fields") or {})
    return labels, set()


def expected_absent(check: dict) -> set[str]:
    """Fields the baseline records as legitimately blank on the page."""
    return {item.get("field") for item in check.get("expect") or []
            if item.get("match") == "absent"}


def allowed_hosts(site: dict) -> set[str]:
    """Hosts that count as this county's own portal when evidence is graded.

    Some portals split the search page from the record page across two county
    hosts: Scott searches on www2.co.scott.mn.us and prints the datalet on
    publicaccess.scottcountymn.gov. A site declares the record host in
    `evidence_hosts`; anything undeclared is still refused as another portal.
    """
    hosts = set()
    for url in [site.get("recorder_entry")] + list(site.get("evidence_hosts") or []):
        text = str(url or "").strip()
        # `evidence_hosts` holds bare hosts; urlparse needs a scheme to read one.
        host = host_of(text if "://" in text else "//" + text)
        if host:
            hosts.add(host)
    return hosts


def check_entry(root: str, site: dict, check: dict, result: dict, max_age_days: int,
                now: datetime) -> dict:
    """Validate one verifier result and return the baseline record for it."""
    where = f"{site['id']} ({result.get('adapter') or 'adapter'})"
    status = result.get("status")
    if status != "pass":
        raise PromotionError(
            f"{where}: the live run did not pass (status {status!r}"
            + (f": {result.get('reason')}" if result.get("reason") else "")
            + "). Fix the adapter or re-record; a failing run cannot promote or keep "
              "an `automated` claim.")

    seen_host = host_of(result.get("url"))
    wanted_hosts = allowed_hosts(site)
    if not seen_host:
        raise PromotionError(f"{where}: the report has no URL, so there is no evidence the "
                             "portal was actually read.")
    if wanted_hosts and seen_host not in wanted_hosts:
        raise PromotionError(
            f"{where}: the run read {seen_host!r} but this site's portal is "
            f"{', '.join(sorted(wanted_hosts))}. A result from another portal (or a redirect "
            "to a login) is not evidence for this site.")

    fields = {key: value for key, value in (result.get("fields") or {}).items()
              if value not in (None, "", [])}
    if not fields:
        raise PromotionError(
            f"{where}: the run extracted no fields, so the landmark was never read. "
            "That is a Stuck run, not a pass.")

    finished = utc(result.get("finished_utc")) or utc(result.get("started_utc"))
    if finished is None:
        raise PromotionError(f"{where}: the report has no finished_utc; re-run the verifier "
                             "with --report so the baseline carries a timestamp.")
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    age = now - finished
    if age > timedelta(days=max_age_days):
        raise PromotionError(
            f"{where}: stale baseline — the run finished {finished.isoformat()} "
            f"({age.days} days ago), older than --max-age-days {max_age_days}. Re-run the "
            "verifier against the live portal.")

    labels, _ = adapter_labels(root, result.get("adapter") or site["id"])
    absent = expected_absent(check)
    missing = sorted(label for label in labels - absent if label not in fields)
    if missing:
        raise PromotionError(
            f"{where}: adapter label(s) {missing} did not come back from the live page. "
            "The selectors are wrong or the page changed; fix the adapter before promoting.")

    return {
        "result": "pass",
        "adapter": result.get("adapter"),
        "url": result.get("url"),
        "checked_utc": result.get("finished_utc") or result.get("started_utc"),
        "labels_present": sorted(labels & set(fields)),
        "labels_expected_absent": sorted(labels & absent),
        "fields_read": sorted(fields),
    }


def promote(report_path: str, root: str = ROOT, dry_run: bool = False,
            allow_synthetic: bool = False, max_age_days: int = 30) -> dict:
    report = load(report_path, "verifier report")
    results = {}
    raw_results = report.get("results") if isinstance(report, dict) else report
    if not isinstance(raw_results, list):
        raise PromotionError("verifier report has no 'results' array; write it with "
                             "scripts/verify_live_adapters.py --report <path>")
    for result in raw_results:
        if isinstance(result, dict) and result.get("id"):
            results[str(result["id"])] = result
        if isinstance(result, dict) and result.get("adapter"):
            results.setdefault(str(result["adapter"]), result)
    if not results:
        raise PromotionError("verifier report is empty; nothing to promote")

    coverage_path = os.path.join(root, COVERAGE)
    checks_path = os.path.join(root, CHECKS)
    counties_path = os.path.join(root, "packs", "mn", "counties.json")
    data = load(coverage_path, "coverage data")
    checks_doc = load(checks_path, "live_checks.json")
    counties_doc = load(counties_path, "county registry")

    def sync_county(name: str | None, status: str) -> None:
        """Carry the site's status to its county row and runner tier.

        The published coverage table is generated from `coverage.counties`, and
        `validate.py` requires that row's status to agree with `counties.json`. A
        promotion that only flips the site leaves the county claiming
        `needs_recording` (or `automated` after a revocation), so both move here.
        """
        if not name:
            return
        for county in data.get("counties") or []:
            if county.get("name") == name:
                county["status"] = status
        for county in counties_doc.get("counties") or []:
            if county.get("name") == name:
                county["tier"] = "automated" if status == "automated" else "recipe_unverified"
    known_checks = {str(check.get("id")): check for check in checks_doc.get("checks") or []}
    verification = checks_doc.setdefault("verification", {})

    now = datetime.now(timezone.utc)
    promoted, refreshed, demoted, skipped = [], [], [], []
    changed = False

    for site in list(data.get("sites") or []) + list(data.get("fixtures") or []):
        if site.get("synthetic") and not allow_synthetic:
            skipped.append(f"{site['id']}: synthetic fixture (pass --allow-synthetic)")
            continue
        matched = site_results(site, results)
        if not matched:
            continue
        current = site.get("status")
        entry = None
        try:
            if current == "needs_recording":
                raise PromotionError(
                    f"{site['id']}: status is 'needs_recording'. Ingest a recording first "
                    "(scripts/ingest_recording.py); promotion only moves recorded -> automated.")
            per_adapter = {}
            for adapter, result in matched.items():
                check = known_checks.get(adapter)
                if check is None:
                    raise PromotionError(
                        f"{site['id']}: packs/mn/rpa/live_checks.json has no check for adapter "
                        f"{adapter!r}, so there is no baseline to promote against. Add the "
                        "landmark expectations first.")
                per_adapter[adapter] = check_entry(root, site, check, result, max_age_days, now)
            stamps = sorted(item["checked_utc"] for item in per_adapter.values())
            entry = {
                "result": "pass",
                "verified_utc": stamps[-1],
                "checked_host": host_of(next(iter(per_adapter.values()))["url"]),
                "entry_url": site.get("recorder_entry"),
                "landmark": next(iter(matched.values())).get("landmark") or site.get("landmark"),
                "landmark_present": True,
                "labels": sorted({label for item in per_adapter.values()
                                  for label in item["labels_present"]}),
                "adapters": {adapter: {key: item[key] for key in
                                       ("result", "url", "checked_utc", "labels_present",
                                        "labels_expected_absent", "fields_read")}
                             for adapter, item in per_adapter.items()},
                "report": os.path.basename(report_path),
                "report_sha256": hashlib.sha256(
                    json.dumps(report, sort_keys=True).encode("utf-8")).hexdigest(),
                "report_checked_utc": report.get("checked_utc") if isinstance(report, dict) else None,
            }
        except PromotionError as error:
            if current == "automated":
                # The claim no longer has evidence: revoke it rather than leave it standing.
                site["status"] = "recorded"
                site["verified_utc"] = None
                verification[site["id"]] = {
                    "result": "fail",
                    "reason": str(error),
                    "checked_utc": now.isoformat().replace("+00:00", "Z"),
                    "entry_url": site.get("recorder_entry"),
                    "adapters": {adapter: {"result": result.get("status")}
                                 for adapter, result in matched.items()},
                }
                demoted.append(f"{site['id']}: {error}")
                sync_county(site.get("county"), "recorded")
                changed = True
                continue
            raise

        was = site.get("status")
        site["status"] = "automated"
        site["verified_utc"] = entry["verified_utc"]
        verification[site["id"]] = entry
        sync_county(site.get("county"), "automated")
        (refreshed if was == "automated" else promoted).append(site["id"])
        changed = True

    if not changed:
        raise PromotionError(
            "the report matched no site in packs/mn/coverage.json. The report is keyed by "
            "adapter id; check that the site lists that adapter.")

    rendered = {}
    if not dry_run:
        # Persist the status and the baseline *before* rendering, so the page and
        # docs are generated from the state this run just established. Rendering
        # first produced a page one promotion behind and tripped --check.
        with open(coverage_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        with open(checks_path, "w", encoding="utf-8") as handle:
            json.dump(checks_doc, handle, indent=2)
            handle.write("\n")
        with open(counties_path, "w", encoding="utf-8") as handle:
            json.dump(counties_doc, handle, indent=2)
            handle.write("\n")

        sys.path.insert(0, os.path.join(root, "scripts"))
        import build_coverage  # noqa: E402

        # A fixture is rendered only when this run explicitly opted into fixtures
        # (tests and demos on a temp copy), so a real promotion can never publish one.
        rendered = build_coverage.build(root, include_synthetic=allow_synthetic)
        for relative, content in rendered.items():
            path = os.path.join(root, relative)
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)

    return {
        "promoted": promoted,
        "refreshed": refreshed,
        "demoted": demoted,
        "skipped": skipped,
        "rendered": sorted(rendered),
        "report": report_path,
        "dry_run": dry_run,
        "max_age_days": max_age_days,
        "baseline": os.path.join(CHECKS),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Promote or revoke `automated` from a live-verifier report.")
    parser.add_argument("--report", required=True,
                        help="JSON report written by scripts/verify_live_adapters.py --report")
    parser.add_argument("--root", default=ROOT)
    parser.add_argument("--dry-run", action="store_true", help="check the evidence, write nothing")
    parser.add_argument("--allow-synthetic", action="store_true",
                        help="allow a fixture site (tests and demos only)")
    parser.add_argument("--max-age-days", type=int, default=30,
                        help="refuse a run older than this (default 30)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = promote(args.report, root=args.root, dry_run=args.dry_run,
                         allow_synthetic=args.allow_synthetic, max_age_days=args.max_age_days)
    except PromotionError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    for site in result["promoted"]:
        print(f"promoted   {site}: recorded -> automated")
    for site in result["refreshed"]:
        print(f"refreshed  {site}: automated confirmed by this run")
    for site in result["demoted"]:
        print(f"demoted    {site}")
    for site in result["skipped"]:
        print(f"skipped    {site}")
    print(f"baseline   {result['baseline']}")
    if result["rendered"]:
        print("regenerated " + ", ".join(result["rendered"]))
    if result["dry_run"]:
        print("dry run    nothing written")
    print()
    print("next: python3 scripts/validate.py && git add -A")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
