#!/usr/bin/env python3
"""Validate kit data: workspace config, counties, adapters, and required files.

Runs with no third-party packages so it works inside a plain `.zip` install and
in CI. Implements a deliberately small JSON Schema subset (the keywords the
kit's own schemas use) rather than pulling in `jsonschema`.

    python3 scripts/validate.py [--root DIR] [--quiet]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}

STATE_NAMES = {"MN"}
ADAPTER_ACTIONS = {"navigate", "fill", "type", "click", "clickFirst", "press", "wait", "waitFor",
                   "extract", "screenshot", "dismiss"}
EXTRACT_STRATEGIES = {"labeled_lines", "css", "table_rows", "regex", "labeled_table"}

MN_COUNTY_COUNT = 87
TIER_VALUES = {"automated", "recipe_unverified", "manual"}
COVERAGE_STATUSES = {"automated", "recorded", "needs_recording", "manual"}
# coverage.json speaks in outcomes; counties.json speaks in runner tiers.
STATUS_TO_TIER = {
    "automated": "automated",
    "recorded": "recipe_unverified",
    "needs_recording": "recipe_unverified",
    "manual": "manual",
}


class Problems:
    def __init__(self) -> None:
        self.items: list[str] = []

    def add(self, message: str) -> None:
        self.items.append(message)

    def __bool__(self) -> bool:
        return bool(self.items)


def load_json(path: str, problems: Problems):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        problems.add(f"missing file: {path}")
    except json.JSONDecodeError as error:
        problems.add(f"invalid JSON in {path}: {error}")
    return None


def matches_type(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    return isinstance(value, TYPES[name])


def validate_node(value, schema: dict, path: str, problems: Problems) -> None:
    if not isinstance(schema, dict):
        return

    if "const" in schema and value != schema["const"]:
        problems.add(f"{path}: must equal {schema['const']!r} (got {value!r})")

    if "enum" in schema and value not in schema["enum"]:
        problems.add(f"{path}: {value!r} not one of {schema['enum']}")

    expected = schema.get("type")
    if expected:
        names = expected if isinstance(expected, list) else [expected]
        if not any(matches_type(value, name) for name in names):
            problems.add(f"{path}: expected type {expected}, got {type(value).__name__}")
            return

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            problems.add(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            problems.add(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            problems.add(f"{path}: {value!r} does not match {schema['pattern']}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            problems.add(f"{path}: {value} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            problems.add(f"{path}: {value} > maximum {schema['maximum']}")

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                problems.add(f"{path}: missing required property '{key}'")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    problems.add(f"{path}: unexpected property '{key}'")
        for key, subschema in properties.items():
            if key in value:
                validate_node(value[key], subschema, f"{path}.{key}", problems)

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            problems.add(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            problems.add(f"{path}: more than {schema['maxItems']} items")
        if schema.get("uniqueItems"):
            seen, dupes = set(), set()
            for item in value:
                marker = json.dumps(item, sort_keys=True) if isinstance(item, (dict, list)) else item
                if marker in seen:
                    dupes.add(marker)
                seen.add(marker)
            if dupes:
                problems.add(f"{path}: duplicate items {sorted(map(str, dupes))}")
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                validate_node(item, items, f"{path}[{index}]", problems)


def check_config(root: str, problems: Problems) -> dict | None:
    schema_path = os.path.join(root, "config", "workspace.schema.json")
    default_path = os.path.join(root, "config", "workspace.default.json")
    schema = load_json(schema_path, problems)
    default = load_json(default_path, problems)
    if schema is None or default is None:
        return None
    validate_node(default, schema, "workspace.default", problems)

    local_path = os.path.join(root, "config", "workspace.local.json")
    if os.path.isfile(local_path):
        local = load_json(local_path, problems)
        if local is not None:
            validate_node(local, schema, "workspace.local", problems)
    return default


def check_counties(root: str, problems: Problems) -> list[dict]:
    path = os.path.join(root, "packs", "mn", "counties.json")
    data = load_json(path, problems)
    if not isinstance(data, dict):
        return []
    counties = data.get("counties")
    if not isinstance(counties, list):
        problems.add("packs/mn/counties.json: expected a 'counties' array")
        return []

    if len(counties) != MN_COUNTY_COUNT:
        problems.add(f"packs/mn/counties.json: expected {MN_COUNTY_COUNT} counties, found {len(counties)}")

    names = set()
    adapters_dir = os.path.join(root, "packs", "mn", "rpa", "adapters")
    for index, county in enumerate(counties):
        where = f"counties[{index}]"
        name = county.get("name")
        if not name:
            problems.add(f"{where}: missing name")
            continue
        where = f"county '{name}'"
        if name in names:
            problems.add(f"{where}: duplicate county name")
        names.add(name)

        tier = county.get("tier")
        if tier not in TIER_VALUES:
            problems.add(f"{where}: tier {tier!r} not in {sorted(TIER_VALUES)}")
        if county.get("state", "MN") not in STATE_NAMES:
            problems.add(f"{where}: unexpected state {county.get('state')!r}")

        portal = county.get("portal_url")
        if tier in {"automated", "recipe_unverified"}:
            if not portal:
                problems.add(f"{where}: {tier} county needs portal_url")
            elif not str(portal).startswith("https://"):
                problems.add(f"{where}: portal_url should be https ({portal})")
            if not county.get("search_by"):
                problems.add(f"{where}: {tier} county needs search_by")

        adapter = county.get("adapter")
        if adapter:
            adapter_path = os.path.join(adapters_dir, adapter)
            if not os.path.isfile(adapter_path):
                problems.add(f"{where}: adapter file not found: packs/mn/rpa/adapters/{adapter}")
        elif tier == "automated":
            problems.add(f"{where}: tier 'automated' requires an adapter")

        if tier == "manual" and not county.get("lookup_hint"):
            problems.add(f"{where}: manual counties need a lookup_hint")
    return counties


def check_coverage(root: str, problems: Problems, counties: list[dict]) -> None:
    """The coverage data file drives the published page and docs, so it must agree
    with the runner's county registry instead of drifting away from it."""
    path = os.path.join(root, "packs", "mn", "coverage.json")
    data = load_json(path, problems)
    if not isinstance(data, dict):
        return

    sites = data.get("sites")
    if not isinstance(sites, list) or not sites:
        problems.add("packs/mn/coverage.json: expected a non-empty 'sites' array")
        return

    ids, hosts = set(), {}
    adapters_dir = os.path.join(root, "packs", "mn", "rpa", "adapters")
    for index, site in enumerate(sites + list(data.get("fixtures") or [])):
        where = f"coverage site '{site.get('id') or index}'"
        if not site.get("id"):
            problems.add(f"{where}: missing id")
            continue
        if site["id"] in ids:
            problems.add(f"{where}: duplicate id")
        ids.add(site["id"])
        if site.get("status") not in COVERAGE_STATUSES:
            problems.add(f"{where}: status {site.get('status')!r} not in {sorted(COVERAGE_STATUSES)}")
        entry = str(site.get("recorder_entry") or "")
        if not entry.startswith("https://"):
            problems.add(f"{where}: recorder_entry must be https")
        else:
            host = entry.split("//", 1)[1].split("/", 1)[0].lower()
            if host in hosts:
                problems.add(f"{where}: host {host} already used by {hosts[host]}")
            hosts[host] = site["id"]
        if site.get("status") == "automated" and not site.get("verified_utc"):
            problems.add(f"{where}: automated sites need verified_utc")
        if site.get("synthetic"):
            # A fixture is never published and never has a real adapter checked in;
            # tests create it in a temporary tree.
            continue
        for adapter in site.get("adapters") or []:
            if not os.path.isfile(os.path.join(adapters_dir, adapter)):
                problems.add(f"{where}: adapter file not found: packs/mn/rpa/adapters/{adapter}")
        if site.get("status") == "needs_recording" and not site.get("guide_steps"):
            problems.add(f"{where}: needs_recording sites need guide_steps for the recording guide")

    entries = data.get("counties")
    if not isinstance(entries, list) or len(entries) != MN_COUNTY_COUNT:
        problems.add(f"packs/mn/coverage.json: expected {MN_COUNTY_COUNT} counties, "
                     f"found {len(entries) if isinstance(entries, list) else 'none'}")
        return
    by_name = {county.get("name"): county for county in counties}
    coverage_names = set()
    for entry in entries:
        name = entry.get("name")
        coverage_names.add(name)
        where = f"coverage county '{name}'"
        if entry.get("status") not in COVERAGE_STATUSES:
            problems.add(f"{where}: status {entry.get('status')!r} not in {sorted(COVERAGE_STATUSES)}")
        county = by_name.get(name)
        if county is None:
            problems.add(f"{where}: not in packs/mn/counties.json")
            continue
        expected = STATUS_TO_TIER.get(entry.get("status"))
        if expected and county.get("tier") != expected:
            problems.add(f"{where}: status {entry.get('status')!r} implies tier {expected!r}, "
                         f"but counties.json has {county.get('tier')!r}")
        site_id = entry.get("site_id")
        if site_id and site_id not in ids:
            problems.add(f"{where}: site_id {site_id!r} is not a coverage site")
    missing = set(by_name) - coverage_names
    if missing:
        problems.add(f"packs/mn/coverage.json: missing counties {sorted(missing)}; "
                     "every county must be listed")


def check_verification_baselines(root: str, problems: Problems) -> None:
    """An `automated` claim needs a passing, matching baseline entry.

    Promotion (`scripts/promote_coverage.py`) is the only writer of both sides, so a
    hand-edited status shows up here as a coverage site with no evidence.
    """
    coverage = load_json(os.path.join(root, "packs", "mn", "coverage.json"), problems)
    checks = load_json(os.path.join(root, "packs", "mn", "rpa", "live_checks.json"), problems)
    if not isinstance(coverage, dict) or not isinstance(checks, dict):
        return
    baseline = checks.get("verification") or {}
    if not isinstance(baseline, dict):
        problems.add("packs/mn/rpa/live_checks.json: 'verification' must be an object")
        return
    known = {str(check.get("id")) for check in checks.get("checks") or []}
    sites = list(coverage.get("sites") or []) + list(coverage.get("fixtures") or [])
    ids = {site.get("id") for site in sites}

    for site in sites:
        site_id = site.get("id")
        entry = baseline.get(site_id)
        if site.get("status") == "automated":
            if not site.get("verified_utc"):
                problems.add(f"coverage site '{site_id}': automated without verified_utc")
            if not isinstance(entry, dict):
                problems.add(
                    f"coverage site '{site_id}': automated but packs/mn/rpa/live_checks.json "
                    f"has no 'verification.{site_id}' baseline. Run "
                    "scripts/promote_coverage.py --report <verifier.json>; never hand-edit the status.")
                continue
            if entry.get("result") != "pass":
                problems.add(f"coverage site '{site_id}': automated but baseline result is "
                             f"{entry.get('result')!r}, not 'pass'")
            if entry.get("verified_utc") != site.get("verified_utc"):
                problems.add(
                    f"coverage site '{site_id}': verified_utc {site.get('verified_utc')!r} does not "
                    f"match baseline verified_utc {entry.get('verified_utc')!r}")
            entry_host = str(entry.get("entry_url") or "")
            site_host = str(site.get("recorder_entry") or "")
            if entry_host and site_host and entry_host.split("//")[-1].split("/")[0].lower() != \
                    site_host.split("//")[-1].split("/")[0].lower():
                problems.add(f"coverage site '{site_id}': baseline entry_url host does not "
                             f"match recorder_entry ({entry_host} vs {site_host})")
            if not entry.get("checked_host"):
                problems.add(f"coverage site '{site_id}': baseline is missing checked_host")
            if not entry.get("landmark_present"):
                problems.add(f"coverage site '{site_id}': baseline is missing landmark_present=true")
            if not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("report_sha256") or "")):
                problems.add(f"coverage site '{site_id}': baseline has no report_sha256 provenance")
            adapters = entry.get("adapters") or {}
            for name in site.get("adapters") or []:
                adapter_id = name[:-5] if name.endswith(".json") else name
                record = adapters.get(adapter_id) or {}
                if record.get("result") != "pass":
                    problems.add(f"coverage site '{site_id}': baseline has no passing result for "
                                 f"adapter '{adapter_id}'")
                if adapter_id not in known:
                    problems.add(f"coverage site '{site_id}': adapter '{adapter_id}' has no check "
                                 "in live_checks.json to promote against")
            if not entry.get("labels") and not entry.get("adapters"):
                problems.add(f"coverage site '{site_id}': baseline records no labels or adapters")
        elif isinstance(entry, dict) and entry.get("result") == "pass":
            problems.add(
                f"coverage site '{site_id}': has a passing baseline but status is "
                f"{site.get('status')!r}. Run scripts/promote_coverage.py --report <verifier.json> "
                "or re-run the verifier if the claim was revoked.")

    for key in baseline:
        if key not in ids:
            problems.add(f"packs/mn/rpa/live_checks.json: baseline 'verification.{key}' has no "
                         "matching coverage site")


def check_adapters(root: str, problems: Problems) -> list[dict]:
    directory = os.path.join(root, "packs", "mn", "rpa", "adapters")
    if not os.path.isdir(directory):
        problems.add("missing directory: packs/mn/rpa/adapters")
        return []
    adapters = []
    for filename in sorted(os.listdir(directory)):
        if not filename.endswith(".json"):
            continue
        path = os.path.join(directory, filename)
        data = load_json(path, problems)
        if not isinstance(data, dict):
            continue
        adapters.append(data)
        where = f"adapter {filename}"
        for field in ("id", "portal_host", "start_url", "steps"):
            if field not in data:
                problems.add(f"{where}: missing '{field}'")
        if not str(data.get("start_url", "")).startswith("https://"):
            problems.add(f"{where}: start_url must be https")
        steps = data.get("steps") or []
        if not isinstance(steps, list) or not steps:
            problems.add(f"{where}: needs a non-empty steps array")
        for index, step in enumerate(steps):
            action = step.get("action")
            if action not in ADAPTER_ACTIONS:
                problems.add(f"{where}: steps[{index}] unknown action {action!r}")
            if action in {"fill", "type", "click", "clickFirst", "waitFor", "press"} and not step.get("selector"):
                problems.add(f"{where}: steps[{index}] ({action}) needs a selector")
            if action == "navigate" and not step.get("url"):
                problems.add(f"{where}: steps[{index}] (navigate) needs a url")
        extract = data.get("extract")
        if not isinstance(extract, dict) or extract.get("strategy") not in EXTRACT_STRATEGIES:
            problems.add(f"{where}: extract.strategy must be one of {sorted(EXTRACT_STRATEGIES)}")
        elif extract.get("strategy") == "css":
            for field, selection in (extract.get("selectors") or {}).items():
                if isinstance(selection, dict):
                    if not selection.get("selector"):
                        problems.add(f"{where}: selectors.{field} needs a 'selector'")
                elif not isinstance(selection, str) or not selection.strip():
                    problems.add(f"{where}: selectors.{field} must be a selector string or a {{selector, attribute}} object")
        elif extract.get("strategy") == "regex":
            for field, pattern in (extract.get("patterns") or {}).items():
                try:
                    re.compile(pattern)
                except re.error as error:
                    problems.add(f"{where}: patterns.{field} is not a valid regex ({error})")
        elif extract.get("strategy") == "labeled_lines" and not (extract.get("labels") or {}):
            problems.add(f"{where}: labeled_lines needs a non-empty labels map")
        elif extract.get("strategy") == "labeled_table":
            fields = extract.get("fields") or {}
            if not fields:
                problems.add(f"{where}: labeled_table needs a non-empty fields map")
            for field, plan in fields.items():
                # A plan is either a table row or an inline label (`PARID: ...`),
                # which GCS datalets print in a heading rather than a row.
                if isinstance(plan, dict) and str(plan.get("inline") or "").strip():
                    continue
                if not isinstance(plan, dict) or not str(plan.get("row") or "").strip():
                    problems.add(f"{where}: fields.{field} needs a 'row' label or an 'inline' label")
                elif plan.get("column") not in (None, "latest"):
                    problems.add(f"{where}: fields.{field}.column must be 'latest' when set")
        # A label/value page can also carry one grid worth reading (Washington's
        # payment history), so labeled_lines may declare a `tables` sub-spec.
        if isinstance(extract, dict) and extract.get("tables"):
            for field, plan in (extract["tables"].get("fields") or {}).items():
                if not isinstance(plan, dict) or not (str(plan.get("row") or "").strip()
                                                      or str(plan.get("inline") or "").strip()):
                    problems.add(f"{where}: tables.fields.{field} needs a 'row' label")
        if "verified_utc" not in data:
            problems.add(f"{where}: missing verified_utc (use null when unverified)")
    return adapters


def check_required_files(root: str, problems: Problems) -> None:
    required = [
        "AGENTS.md",
        "README.md",
        "LICENSE",
        "TODO.md",
        "HISTORY.md",
        "config/workspace.schema.json",
        "config/workspace.default.json",
        "skills/onboard-shop/SKILL.md",
        "skills/intake-order/SKILL.md",
        "skills/precheck-mn/SKILL.md",
        "skills/defect-outreach/SKILL.md",
        "skills/report-portal-issue/SKILL.md",
        "packs/mn/PACK.md",
        "packs/mn/counties.json",
        "packs/mn/coverage.json",
        "packs/mn/COVERAGE.md",
        "extension/RECORDING_GUIDE.md",
        "scripts/build_coverage.py",
        "scripts/ingest_recording.py",
        "scripts/promote_coverage.py",
        "packs/_template/PACK.md",
        "templates/defect_builder.html",
        "templates/seller_info_clarification.md",
        "templates/municipal_assessment_request.md",
        "templates/hoa_estoppel_request.md",
        "templates/payoff_prep_request.md",
        "vendor/maillayer.js",
        "scripts/state_manager.py",
        "scripts/update_kit.py",
        "scripts/scrub_and_report.py",
        "extension/manifest.json",
        "extension/guide.html",
        "extension/walkthroughs.json",
        "scripts/capture_daemon.py",
        "recorder/recorder.js",
        "recorder/index.html",
    ]
    for relative in required:
        if not os.path.isfile(os.path.join(root, relative)):
            problems.add(f"missing required file: {relative}")

    for playbook in (
        "hennepin_tax.md", "ramsey_tax.md", "dakota_tax.md", "anoka_tax.md",
        "washington_tax.md", "scott_carver_tax.md", "mcro_courts.md",
        "mnsos_entities.md", "manual_county_card.md",
    ):
        path = os.path.join(root, "packs", "mn", "playbooks", playbook)
        if not os.path.isfile(path):
            problems.add(f"missing playbook: packs/mn/playbooks/{playbook}")

    manifest_path = os.path.join(root, "extension", "manifest.json")
    manifest = load_json(manifest_path, problems) if os.path.isfile(manifest_path) else None
    if isinstance(manifest, dict):
        if manifest.get("manifest_version") != 3:
            problems.add("extension/manifest.json: manifest_version must be 3")
        if not manifest.get("version"):
            problems.add("extension/manifest.json: missing version")


def validate(root: str = ".") -> Problems:
    problems = Problems()
    check_config(root, problems)
    counties = check_counties(root, problems)
    check_coverage(root, problems, counties)
    check_verification_baselines(root, problems)
    check_adapters(root, problems)
    check_required_files(root, problems)
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Title Agent Kit data files")
    parser.add_argument("--root", default=".")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    problems = validate(args.root)
    if problems:
        print(f"{len(problems.items)} problem(s):", file=sys.stderr)
        for item in problems.items:
            print(f"  - {item}", file=sys.stderr)
        return 1
    if not args.quiet:
        print("OK — config, counties, adapters, playbooks and extension manifest all valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
