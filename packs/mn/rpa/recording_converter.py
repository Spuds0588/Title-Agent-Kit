#!/usr/bin/env python3
"""Turn a recorder export into an adapter, or merge it into an existing one.

The helper extension records what a human actually did on a portal: the fields
they typed into, the buttons they pressed, and (at stop time) the label/value
pairs printed on the results page. This module converts that into the adapter
shape `runner.py` replays, so a recorded session becomes a working recipe with
one command instead of hand-written JSON.

    python3 scripts/recording_to_adapter.py --recording ramsey_tax.json --merge
    python3 scripts/recording_to_adapter.py --recording rec.json --county Ramsey --write /tmp/draft.json

Rules this module will not break:

- A recording never makes an adapter verified. `verified_utc` stays null; only
  `scripts/verify_live_adapters.py` can prove a recipe works.
- Recorded values are landmarks, so they are replaced with `{{placeholders}}`.
  A value that cannot be mapped is kept verbatim *and* reported, never silently
  templated into something wrong.
- An existing adapter that is already verified is not overwritten unless --force
  is passed, because a fresh recording of one page can lose tuned steps.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import urlparse

SCHEMA_VERSION = 1

# Canonical adapter fields and the portal labels that mean them. Matched against
# the label text captured on the results page.
FIELD_ALIASES = {
    "parcel_id": (
        "parcel id", "parcel number", "parcel_id", "pid", "pin", "property id",
        "property id number", "apn", "parcel",
    ),
    "owner_name": (
        "owner", "owner name", "owners", "taxpayer", "taxpayer name",
        "taxpayer name and address",
    ),
    "property_address": (
        "property address", "address", "situs address", "location", "property location",
    ),
    "tax_year": ("tax year", "year", "assessment year", "payable year"),
    "total_tax": (
        "total tax", "total taxes", "taxes due", "total due", "net tax",
        "total net tax", "tax amount",
    ),
    "assessed_value": (
        "assessed value", "market value", "estimated market value",
        "taxable market value", "total market value", "valuation",
    ),
    "land_system": ("torrens", "abstract or torrens", "land system", "land status"),
    "property_type": ("property type", "use type", "class", "property class"),
}

# Buttons that are really "get this dialog out of the way", not part of the search.
DISMISS_WORDS = {
    "agree", "i agree", "accept", "i accept", "accept all", "accept cookies",
    "accept & continue", "accept and continue", "ok", "got it", "continue",
    "close", "dismiss",
}

# A blank page-value is not useful as an extraction anchor.
MIN_VALUE_LENGTH = 1
MAX_PAGE_FIELDS = 250


class ConversionError(RuntimeError):
    """The recording cannot be turned into an adapter without a human decision."""


def _normalize_label(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().rstrip(":").lower())


def match_field(label: str) -> str | None:
    """Canonical adapter field for a portal label, or None if unmapped."""
    normalized = _normalize_label(label)
    if not normalized:
        return None
    for field, aliases in FIELD_ALIASES.items():
        if normalized in aliases:
            return field
    for field, aliases in FIELD_ALIASES.items():
        for alias in aliases:
            if normalized.startswith(alias + " ") or normalized.startswith(alias + "("):
                return field
    return None


def _is_alnum(text: str) -> bool:
    return bool(text) and re.sub(r"[^0-9A-Za-z]", "", text) == text


def infer_placeholder(fill: dict) -> str | None:
    """Replacement template for a recorded fill, or None when it is not obvious.

    Only labels, names, ids and selectors are inspected — never the typed value
    beyond "does it have delimiters", because the value is a landmark and the next
    user will paste their own.
    """
    blob = " ".join(
        str(fill.get(key, "")) for key in ("label", "name", "el_id", "selector", "note")
    ).lower()
    value = str(fill.get("value", ""))

    if re.search(r"parcel|property\s*id|\bpid\b|\bpin\b|\bapn\b|parcelid|\bparid\b", blob):
        return "{{parcel_id_stripped}}" if _is_alnum(value) else "{{parcel_id}}"
    # "Address No." / "House #" is the number box only. Before this, Anoka's
    # #inpNumber got {{address}}, which would type a whole street address into a
    # house-number field.
    if re.search(r"address\s*(no|num|number)\b|house\s*(no|num|number|#)\b|house_no", blob):
        return "{{house_number}}"
    if re.search(r"street\s*address|full\s*street", blob):
        return "{{street_full}}"
    if re.search(r"address|situs|location", blob):
        return "{{address}}"
    if re.search(r"\bstreet\b", blob):
        # A box labelled just "Street" takes the name ("3RD"), not "3RD AVE";
        # street_full belongs in a combined address field.
        return "{{street}}"
    if re.search(r"last\s*name|surname|lastname", blob):
        return "{{last_name}}"
    if re.search(r"first\s*name|given\s*name|firstname", blob):
        return "{{first_name}}"
    if re.search(r"entity|business|company|firm|corporation|llc", blob):
        return "{{entity}}"
    # A plain owner/name search box has no unambiguous placeholder in the runner
    # context, so it is reported for a human decision rather than guessed.
    return None


def _fill_label(step: dict) -> str:
    note = str(step.get("note") or "")
    if note.lower().startswith("field:"):
        return note.split(":", 1)[1].strip()
    return ""


def _looks_like_dismiss(step: dict) -> bool:
    text = _normalize_label(step.get("note") or step.get("text") or "")
    if not text:
        return False
    return text in DISMISS_WORDS or text.startswith("accept")


def _start_url(recipe: dict, entry_url: str | None = None) -> str:
    """Where the adapter begins its run.

    The site's published entry URL wins over the page the recording stopped on:
    that page is usually a session-scoped detail link (`Account.aspx?...&a=5943`),
    which would send every lookup to the landmark parcel the owner recorded.
    """
    pages = recipe.get("pages") or []
    host = str(recipe.get("portal_host") or "")
    entry = str(entry_url or "")
    if entry.startswith("https://"):
        try:
            entry_host = urlparse(entry).hostname or ""
        except ValueError:
            entry_host = ""
        if not host or not entry_host or entry_host == host or host in entry_host:
            return entry
    for page in pages:
        url = str(page.get("url") or "")
        if not url.startswith("https://"):
            continue
        try:
            hostname = urlparse(url).hostname or ""
        except ValueError:
            continue
        if hostname and (hostname == host or host in hostname):
            return url
    start = str(recipe.get("start_url") or "")
    if start.startswith("https://"):
        return start
    raise ConversionError(
        "recording has no https page for its portal_host; open the portal and record again"
    )


def _check_pii(recipe: dict) -> None:
    """Refuse a recording that captured identifiers an adapter must never carry."""
    blob = json.dumps(recipe)
    if re.search(r"\b\d{3}-\d{2}-\d{4}\b", blob):
        raise ConversionError(
            "recording contains what looks like a Social Security number; delete the "
            "export and re-record on a public landmark"
        )


def page_fields(recipe: dict) -> list[dict]:
    """Label/value pairs captured on the results page, de-duplicated and bounded."""
    pairs = []
    seen = set()
    for pair in (recipe.get("page_fields") or [])[:MAX_PAGE_FIELDS]:
        label = str(pair.get("label") or "").strip()
        value = str(pair.get("value") or "").strip()
        if len(label) < 2 or len(value) < MIN_VALUE_LENGTH:
            continue
        key = _normalize_label(label)
        if key in seen:
            continue
        seen.add(key)
        pairs.append({"label": label, "value": value})
    return pairs


def infer_labels(recipe: dict) -> tuple[dict, list[dict]]:
    """Map captured page labels to adapter fields.

    Returns (labels, unmapped) where unmapped pairs are things the human may want
    to add by hand. Nothing is guessed: an unmapped label stays unmapped.
    """
    labels: dict = {}
    unmapped: list = []
    for pair in page_fields(recipe):
        field = match_field(pair["label"])
        if field and field not in labels:
            labels[field] = pair["label"].strip()
        else:
            unmapped.append(pair)
    return labels, unmapped


def _recorded_parcel(recipe: dict) -> str:
    """Digits-only parcel id the recording captured, if any."""
    for pair in recipe.get("page_fields") or []:
        if match_field(str(pair.get("label") or "")) == "parcel_id":
            value = re.sub(r"[^0-9A-Za-z]", "", str(pair.get("value") or ""))
            if value:
                return value
    return ""


def _parameterize_url(url: str, recipe: dict) -> str:
    """Swap the recorded parcel out of a portal-built URL.

    Scott's parcel menu links to `Datalet.aspx?UseSearch=no&pin=275500460`; typed
    verbatim, every later lookup would read the landmark parcel.
    """
    parcel = _recorded_parcel(recipe)
    if parcel and parcel in url:
        return url.replace(parcel, "{{parcel_id_stripped}}")
    return url


def build_steps(recipe: dict, start_url: str) -> tuple[list, list]:
    """Adapter steps plus the issues a human must resolve before this can run."""
    steps: list = [{"action": "navigate", "url": start_url, "settle": 1.2}]
    issues: list = []
    filled: set = set()
    last_click = None

    for step in recipe.get("steps") or []:
        action = step.get("action")
        selector = str(step.get("selector") or "")

        if action == "fill":
            if not selector or selector in filled:
                continue
            filled.add(selector)
            value = str(step.get("value") or "").strip()
            if str(step.get("tag") or "").upper() == "SELECT" and \
                    value.startswith(("https://", "http://")):
                # A menu whose options are URLs (GCS "Property Tax Detail /
                # Statements"). Assigning the URL to a <select> never navigates, so
                # the option's own URL becomes the step, with the parcel parameterized.
                url = _parameterize_url(value, recipe)
                if url == value:
                    issues.append("menu " + selector + ": kept the recorded URL " + value +
                                  "; replace any landmark value with {{parcel_id_stripped}}.")
                steps.append({"action": "navigate", "url": url, "settle": 1.5,
                              "note": "menu option"})
                continue
            placeholder = infer_placeholder({**step, "label": _fill_label(step)})
            if placeholder is None:
                issues.append(
                    f"fill {selector}: kept the recorded value {step.get('value')!r}. "
                    "If this is a lookup input, replace it with a placeholder such as "
                    "{{parcel_id}}, {{address}} or {{entity}}."
                )
                steps.append({"action": "fill", "selector": selector,
                              "value": str(step.get("value") or "")})
            else:
                steps.append({"action": "fill", "selector": selector, "value": placeholder})
            continue

        if action == "click":
            if not selector:
                issues.append("a click was recorded without a selector and was dropped")
                continue
            if _looks_like_dismiss(step):
                steps.append({"action": "dismiss", "text": str(step.get("note") or "").strip(),
                              "optional": True, "settle": 0.8})
                continue
            if selector == last_click:
                continue  # double-fire from the browser, not a real second click
            steps.append({"action": "click", "selector": selector})
            last_click = selector
            continue

        if action in {"submit", "press"}:
            if selector:
                steps.append({"action": "click", "selector": selector,
                              "note": "form submit" if action == "submit" else None})
            continue

    # Portals are usually asynchronous: give the result page a moment to paint.
    steps.append({"action": "wait", "seconds": 1.0})
    if len(steps) <= 2:
        issues.append("no fills or clicks were recorded after the first page load")
    return steps, issues


def convert(recipe: dict, county: str | None = None, adapter_id: str | None = None,
            entry_url: str | None = None) -> tuple[dict, dict]:
    """Build an adapter draft from a recording. Returns (adapter, report)."""
    if not isinstance(recipe, dict):
        raise ConversionError("recording is not a JSON object")
    if int(recipe.get("schema_version") or 0) > SCHEMA_VERSION:
        raise ConversionError(
            f"recording schema_version {recipe.get('schema_version')} is newer than this kit"
        )
    _check_pii(recipe)

    start_url = _start_url(recipe, entry_url)
    host = str(recipe.get("portal_host") or "")
    ident = adapter_id or str(recipe.get("id") or "").strip()
    if not ident:
        raise ConversionError("recording has no id; pass --adapter-id")

    steps, issues = build_steps(recipe, start_url)
    labels, unmapped = infer_labels(recipe)

    adapter = {
        "id": ident,
        "state": "MN",
        "portal_host": host,
        "target_kind": str(recipe.get("target_kind") or "parcel"),
        "start_url": start_url,
        "verified_utc": None,
        "verification_evidence": None,
        "recorded_utc": recipe.get("recorded_utc"),
        "recorded_by": recipe.get("recorded_by"),
        "recorded_landmark": next(
            (
                {"field": str(step.get("selector")), "value": str(step.get("value"))}
                for step in (recipe.get("steps") or [])
                if step.get("action") == "fill" and step.get("value")
            ),
            None,
        ),
        "steps": steps,
        "extract": {
            "strategy": "labeled_lines",
            "labels": labels,
        },
        "notes": [
            "Steps generated from a recorded session by packs/mn/rpa/recording_converter.py.",
            "verified_utc is null: run scripts/verify_live_adapters.py before claiming any "
            "value from this adapter.",
        ],
    }
    if county:
        adapter["county"] = county

    report = {
        "adapter_id": ident,
        "portal_host": host,
        "start_url": start_url,
        "county": county,
        "steps": len(steps),
        "fills": sum(1 for step in steps if step["action"] == "fill"),
        "clicks": sum(1 for step in steps if step["action"] in {"click", "dismiss"}),
        "labels": labels,
        "unmapped_page_fields": unmapped,
        "issues": issues,
        "page_field_count": len(page_fields(recipe)),
        "verified": False,
    }
    report["problems"] = structural_problems(adapter)
    return adapter, report


def merge(existing: dict, draft: dict, force: bool = False) -> dict:
    """Refresh an existing adapter's steps from the draft, keeping human tuning."""
    if existing.get("verified_utc") and not force:
        raise ConversionError(
            "refusing to overwrite an adapter that is already verified "
            f"({existing.get('id')} verified {existing['verified_utc']}); pass --force "
            "only if you intend to re-verify it afterwards"
        )
    merged = dict(existing)
    merged["steps"] = draft["steps"]
    merged["start_url"] = existing.get("start_url") or draft["start_url"]
    existing_extract = dict(existing.get("extract") or {})
    if existing_extract.get("strategy") == "labeled_lines":
        existing_labels = dict(existing_extract.get("labels") or {})
        # A hand-tuned label wins: the recording only knows what was on one page.
        for field, label in (draft.get("extract", {}).get("labels") or {}).items():
            existing_labels.setdefault(field, label)
        existing_extract["labels"] = existing_labels
    # Table-based extraction (`labeled_table`) is hand-written against the page's
    # rows and columns; dropping trace labels into it would mix two schemas and
    # silently change what the next live run reads.
    merged["extract"] = existing_extract or draft["extract"]
    merged["steps_source_utc"] = draft.get("recorded_utc")
    notes = list(existing.get("notes") or [])
    notes.append(
        f"Steps refreshed from a recorded session ({draft.get('recorded_utc')}) "
        "via recording_converter.py; extraction labels were preserved where set."
    )
    merged["notes"] = notes
    # Never carry a verification forward across new steps.
    merged["verified_utc"] = None
    merged["verification_evidence"] = existing.get("verification_evidence") or None
    return merged


def structural_problems(adapter: dict) -> list[str]:
    """Cheap shape check that mirrors what scripts/validate.py enforces."""
    problems = []
    for field in ("id", "portal_host", "start_url", "steps"):
        if field not in adapter:
            problems.append(f"missing '{field}'")
    if not str(adapter.get("start_url", "")).startswith("https://"):
        problems.append("start_url must be https")
    if not adapter.get("steps"):
        problems.append("needs a non-empty steps array")
    for index, step in enumerate(adapter.get("steps") or []):
        action = step.get("action")
        if action not in {
            "navigate", "fill", "click", "clickFirst", "press", "wait",
            "waitFor", "dismiss", "extract", "screenshot",
        }:
            problems.append(f"steps[{index}] unknown action {action!r}")
        if action in {"fill", "click", "clickFirst", "waitFor", "press"} and not step.get("selector"):
            problems.append(f"steps[{index}] ({action}) needs a selector")
        if action == "navigate" and not step.get("url"):
            problems.append(f"steps[{index}] (navigate) needs a url")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert a Title Agent Kit recorder export into an adapter draft."
    )
    parser.add_argument("--recording", required=True, help="recorder .json export")
    parser.add_argument("--adapter-id", default="", help="override the recorded adapter id")
    parser.add_argument("--county", default="", help="county name, e.g. Ramsey")
    parser.add_argument("--merge", default="", help="existing adapter file to refresh")
    parser.add_argument("--write", default="", help="where to write the result (default: stdout)")
    parser.add_argument("--force", action="store_true", help="overwrite a verified adapter")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    args = parser.parse_args(argv)

    try:
        with open(args.recording, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
    except (OSError, json.JSONDecodeError) as error:
        print(f"cannot read recording: {error}", file=sys.stderr)
        return 2

    try:
        draft, report = convert(recipe, county=args.county or None,
                                adapter_id=args.adapter_id or None)
        result = draft
        if args.merge:
            try:
                with open(args.merge, "r", encoding="utf-8") as handle:
                    existing = json.load(handle)
            except (OSError, json.JSONDecodeError) as error:
                print(f"cannot read adapter to merge: {error}", file=sys.stderr)
                return 2
            result = merge(existing, draft, force=args.force)
            report["merged_into"] = os.path.relpath(args.merge)
    except ConversionError as error:
        print(f"conversion refused: {error}", file=sys.stderr)
        return 2

    report["problems"] = structural_problems(result)

    if args.write:
        os.makedirs(os.path.dirname(os.path.abspath(args.write)) or ".", exist_ok=True)
        with open(args.write, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2)
            handle.write("\n")

    if args.json:
        print(json.dumps({"report": report, "adapter": result}, indent=2))
    else:
        print(f"adapter  {report['adapter_id']}  ({report['portal_host']})")
        print(f"start    {report['start_url']}")
        print(f"steps    {report['steps']} ({report['fills']} fill, {report['clicks']} click/dismiss)")
        if report["labels"]:
            print("labels   " + ", ".join(f"{k}='{v}'" for k, v in report["labels"].items()))
        else:
            print("labels   none inferred — the recording captured no results-page labels")
        if report["unmapped_page_fields"]:
            print(f"unmapped {len(report['unmapped_page_fields'])} page field(s): "
                  + ", ".join(pair["label"] for pair in report["unmapped_page_fields"][:8]))
        for issue in report["issues"]:
            print(f"ISSUE    {issue}")
        for problem in report["problems"]:
            print(f"PROBLEM  {problem}")
        if args.write:
            print(f"wrote    {args.write}")
        print()
        print("next: python3 scripts/validate.py")
        print(f"      python3 packs/mn/rpa/runner.py --adapter {report['adapter_id']} "
              f"--parcel <landmark> --headed   # expect status ok")
        print("      then add a baseline in packs/mn/rpa/live_checks.json and run")
        print(f"      python3 scripts/verify_live_adapters.py --only {report['adapter_id']}")
        print("      verified_utc stays null until that verifier passes.")
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
