#!/usr/bin/env python3
"""Deterministic browser runner for Minnesota public portals (Path B).

Drives the user's installed Chrome/Edge in a dedicated profile over the Chrome
DevTools Protocol, following a JSON recipe in `adapters/`. One window, one
lookup at a time, polite delays, circuit breaker on repeated failure.

    python3 packs/mn/rpa/runner.py --help
    python3 packs/mn/rpa/runner.py --county Hennepin --parcel 22-029-24-42-0128 \
        --order-dir orders/2201-main-st --headed
    python3 packs/mn/rpa/runner.py --adapter mnsos_entities --entity "Acme LLC" --json

Exit codes: 0 all requested checks produced a result, 4 at least one check ended
`stuck` (the caller must emit a Stuck handoff), 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cdp import CDPError, Chrome, find_browser  # noqa: E402

ADAPTER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "adapters")
DEFAULT_RAILS = {"min_delay_seconds": 2, "max_delay_seconds": 4, "circuit_breaker_failures": 2}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_adapter(name_or_path: str) -> dict:
    path = name_or_path
    if not os.path.isfile(path):
        candidate = os.path.join(ADAPTER_DIR, name_or_path if name_or_path.endswith(".json")
                                 else f"{name_or_path}.json")
        if os.path.isfile(candidate):
            path = candidate
        else:
            raise SystemExit(f"No adapter found: {name_or_path}")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def parse_address(address: str) -> dict:
    """Split an address into the parts portals actually ask for."""
    text = re.sub(r"[.,]", " ", address or "").strip()
    match = re.match(r"^\s*(\d+[A-Za-z]?)\s+(.*)$", text)
    if not match:
        return {"house_number": "", "street": text, "street_full": text}
    house, rest = match.group(1), match.group(2)
    street = rest.split()[0] if rest else ""
    return {"house_number": house, "street": street, "street_full": rest}


def render(value, context: dict):
    """Interpolate {{placeholders}} inside recipe strings."""
    if not isinstance(value, str):
        return value

    def replace(match):
        key = match.group(1).strip()
        return str(context.get(key, ""))

    return re.sub(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}", replace, value)


def _inline_after_label(line: str, needle_length: int) -> str:
    """Value that sits on the same line as its label.

    Portal rows are not tidy: `Total Due\t$1.46\t$0.06\t$1.52` and
    `1st half tax (due 05/15/2026)\t$18.27` are both label-plus-value on one
    line, with a tab separator and sometimes a parenthetical before the value.
    """
    rest = line[needle_length:].strip()
    while rest[:1] in (":", "-"):
        rest = rest[1:].strip()
    if rest.startswith("("):
        close = rest.find(")")
        if close != -1:
            rest = rest[close + 1:].strip(" \t:-\xa0")
    return rest


_LABEL_LIKE = re.compile(r"^[A-Za-z][A-Za-z &/()'.,-]{1,40}:$")


def _looks_like_label(line: str) -> bool:
    """A short line ending in a colon is a label, not a value.

    Hennepin prints `Total special assessments:` with nothing after it when a
    parcel has none, followed by `Solid waste fee:`. Without this guard the blank
    field silently absorbs the next label and reports garbage as a tax figure.
    """
    return bool(_LABEL_LIKE.match(line.strip()))


def _label_matches(line: str, needle: str) -> bool:
    """True when `line` begins with the label and a real separator.

    The separator requirement keeps 'Total Tax' from matching 'Total Taxes'.
    """
    low = line.lower()
    if not low.startswith(needle):
        return False
    if low == needle:
        return True
    rest = low[len(needle):]
    if rest[0] in ":\t\xa0":
        return True
    return rest.startswith(" (") or rest.startswith(" -") or rest.startswith("\t")


def labelled_lines(text: str, labels: dict, multiline: list[str] | None = None) -> dict:
    """Extract `Label: value` pairs from page text.

    Public parcel pages are label/value text far more often than tidy tables, and
    text anchors survive CSS redesigns that break selectors.
    """
    multiline = multiline or []
    cleaned = [line.strip() for line in text.splitlines() if line.strip()]
    found: dict = {}
    for field, label in labels.items():
        needle = label.rstrip(":").lower()
        value = None
        value_index = None
        for index, line in enumerate(cleaned):
            if not _label_matches(line, needle):
                continue
            inline = _inline_after_label(line, len(needle))
            if inline:
                value = inline
                value_index = index
            else:
                for offset in range(1, 5):
                    if index + offset >= len(cleaned):
                        break
                    candidate = cleaned[index + offset]
                    if _looks_like_label(candidate):
                        # The field is genuinely blank on this page. Report it as
                        # missing rather than borrowing the next label as a value.
                        break
                    value = candidate
                    value_index = index + offset
                    break
            if value is not None:
                break
        if value is None:
            continue
        if field in multiline and value_index is not None:
            # Join following lines until the next "Label:" line. Index-tracked on
            # purpose: the same value can appear twice on a page (owner and
            # taxpayer are often identical).
            collected = [value]
            for position in range(value_index + 1, min(value_index + 4, len(cleaned))):
                if re.match(r"^[A-Za-z][A-Za-z &/()'.-]{2,40}:$", cleaned[position]):
                    break
                collected.append(cleaned[position])
            value = " ".join(collected)
        found[field] = value
    return found


def table_rows(text_or_rows, mapping: dict) -> list[dict]:
    rows = text_or_rows if isinstance(text_or_rows, list) else []
    return rows


_YEAR_CELL = re.compile(r"^(19|20)\d{2}\b")


def _squash(text) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("\xa0", " ")).strip()


def _row_label(row: list) -> str:
    """The label of a portal row, tolerating a leading +/-/= decorator cell.

    Beacon's tax grid puts a symbol in the first cell and the label in the second
    (`| Total Taxes | $41,205.88 | ...`), while the parcel panel puts the label
    first (`Parcel ID | 062822130220`). Both are the same row shape to a reader.
    """
    for cell in row[:2]:
        text = _squash(cell).rstrip(":").strip()
        if re.search(r"[A-Za-z]", text):
            return text.casefold()
    return ""


def _latest_year_cell(table: dict, row_index: int):
    """(cell index, header text) of the newest year column above this row.

    Beacon labels them `2026 Payable`, newest first, so the leftmost year cell is
    the current tax year. Header rows are found above the row rather than assumed
    to be row 0: a title row usually sits in between.
    """
    rows = table.get("rows") or []
    for row in list(reversed(rows[:max(row_index, 0)])) + list(table.get("head") or []):
        years = [(index, _squash(cell)) for index, cell in enumerate(row)
                 if _YEAR_CELL.match(_squash(cell))]
        if len(years) >= 2:
            return years[0]
    return None


def labeled_table(tables, spec: dict) -> dict:
    """Read fields out of portal *tables* by row label, not by CSS id.

    County portals ship label/value tables whose ids are generated per session
    (`ctlBodyPane_ctl05_ctl01_grdTaxation`), so a selector is a poor anchor. Row
    labels and year columns are stable text.

    A field plan is either `{"row": "Owner", "cell": 1}` (second cell of the row)
    or `{"row": "Total Taxes", "column": "latest"}` (the newest year column of
    that row's table), optionally with `"header": true` to return the column
    header instead of the row's value, and `"normalize": "year"` to keep just the
    four-digit year.
    """
    found: dict = {}
    for field, plan in (spec.get("fields") or {}).items():
        if not isinstance(plan, dict):
            continue
        wanted = _squash(plan.get("row")).casefold()
        if not wanted:
            continue
        # `"row": "latest"` means the newest tax-year row. Washington's payment
        # history is a year grid (2026, 2026, 2025, ...) whose newest year must be
        # picked by value, not by trusting the row order.
        latest = wanted == "latest"
        value = None
        for table in tables or []:
            rows = table.get("rows") or []
            if latest:
                # Only a bare year cell counts: the statements table above it has
                # cells like "2026 TAX STATEMENT", which is a document, not a year.
                years = [(int(_squash(row[0])), index) for index, row in enumerate(rows)
                         if row and re.fullmatch(r"(19|20)\d{2}", _squash(row[0]))]
                # Newest year, and within it the first row: payment grids are
                # newest-first, so the earlier index is the later payment.
                newest = max(year for year, _ in years) if years else None
                candidates = [index for year, index in years if year == newest][:1] if years else []
            else:
                candidates = [index for index, row in enumerate(rows)
                              if row and _row_label(row) == wanted]
            for row_index in candidates:
                row = rows[row_index]
                if plan.get("column") == "latest":
                    column = _latest_year_cell(table, row_index)
                    if column is None:
                        break
                    index, header = column
                    value = header if plan.get("header") else (
                        row[index] if index < len(row) else None)
                else:
                    index = int(plan.get("cell", 1))
                    value = row[index] if index < len(row) else None
                if value:
                    value = _squash(value)
                    if plan.get("normalize") == "year":
                        match = re.search(r"(19|20)\d{2}", value)
                        value = match.group(0) if match else value
                break
            if value:
                break
        if value:
            found[field] = value
    return found


def inline_fields(text: str, plans: dict) -> dict:
    """Fields whose value sits after an inline label (`PARID: 06-31-...`).

    GCS/Aumentum datalets print the parcel id in a heading rather than a table
    row, so a `labeled_table` adapter needs one non-table read as well.
    """
    found: dict = {}
    for field, plan in (plans or {}).items():
        if not isinstance(plan, dict) or not plan.get("inline"):
            continue
        value = labelled_lines(text, {field: plan["inline"]}).get(field)
        if value:
            found[field] = value
    return found


def read_tables(chrome: Chrome) -> list:
    """Every table on the page as {head, rows}, read once per extraction."""
    return chrome.evaluate(
        "(() => [...document.querySelectorAll('table')].map(t => ({"
        "  head: t.tHead ? [...t.tHead.rows].map(r => [...r.cells].map(c => (c.innerText || '').trim())) : [],"
        "  rows: [...t.rows].map(r => [...r.cells].map(c => (c.innerText || '').trim())),"
        "})))()"
    ) or []


def extract_with_js(chrome: Chrome, spec: dict) -> dict:
    strategy = spec.get("strategy", "labeled_lines")
    if strategy == "css":
        result = {}
        for field, selection in (spec.get("selectors") or {}).items():
            # A selector is a string, or {selector, attribute} when the value
            # lives in an attribute (href/maxlength/data-*) rather than as text.
            if isinstance(selection, dict):
                selector = selection.get("selector", "")
                attribute = selection.get("attribute")
            else:
                selector = selection
                attribute = None
            if attribute:
                body = "return el.getAttribute(%s);" % json.dumps(attribute)
            else:
                body = ("return (el.value !== undefined && el.value !== '') "
                        "? el.value : el.innerText.trim();")
            try:
                result[field] = chrome.evaluate(
                    "(() => {const el = document.querySelector(%s); "
                    "if (!el) return null; %s})()" % (json.dumps(selector), body)
                )
            except CDPError:
                result[field] = None
        return {k: v for k, v in result.items() if v is not None}

    if strategy == "regex":
        text = chrome.body_text()
        result = {}
        for field, pattern in (spec.get("patterns") or {}).items():
            match = re.search(pattern, text, re.IGNORECASE)
            result[field] = match.group(1).strip() if match and match.groups() else (
                match.group(0).strip() if match else None
            )
        return {k: v for k, v in result.items() if v is not None}

    if strategy == "labeled_table":
        tables = read_tables(chrome)
        result = labeled_table(tables, spec)
        inline = inline_fields(chrome.body_text(), spec.get("fields") or {})
        for field, value in inline.items():
            result.setdefault(field, value)
        for field in (spec.get("fields") or {}):
            result.setdefault(field, None)
        return result

    if strategy == "table_rows":
        row_selector = spec.get("row_selector", "table tr")
        rows = chrome.evaluate(
            "(() => [...document.querySelectorAll(%s)].map(r => r.innerText.replace(/\\s+/g,' ').trim())"
            ".filter(Boolean))()" % json.dumps(row_selector)
        ) or []
        columns = spec.get("columns") or {}
        parsed = []
        for row in rows:
            values = row.split(" ")
            parsed.append({"raw": row, **{k: " ".join(values) for k in columns}})
        return {"rows": parsed, "row_count": len(parsed)}

    # labeled_lines (default)
    text = chrome.body_text()
    labels = spec.get("labels") or {}
    result = labelled_lines(text, labels, spec.get("multiline") or [])
    # A page can be label/value text *and* carry a grid worth reading. Washington's
    # Aumentum account prints `Parcel Number:` in divs and the payment history in a
    # table, so an optional `tables` sub-spec fills in what the text cannot.
    if spec.get("tables"):
        for field, value in labeled_table(read_tables(chrome), spec["tables"]).items():
            result.setdefault(field, value)
    # Some labels share a line with the next column (`PARID: 275500460\tROLL: ...`),
    # so a label pair would return both cells. A pattern extracts just the id.
    for field, pattern in (spec.get("patterns") or {}).items():
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        value = (match.group(1) if match.groups() else match.group(0)).strip()
        if value:
            result[field] = value
    # Anything we could not find stays null so the caller can flag it rather
    # than silently reporting a blank as "clear".
    for field in labels:
        result.setdefault(field, None)
    return result


def run_adapter(chrome: Chrome, adapter: dict, context: dict, screenshot_path: str | None,
                rails: dict) -> dict:
    """Execute one recipe. Returns {status, fields, error, screenshot, url}."""
    started = utc_now()
    failures = 0
    breaker = int(rails.get("circuit_breaker_failures", 2))
    length_s = adapter.get("response_wait_seconds", 1.5)
    followed_tabs: list = []
    try:
        for step in adapter.get("steps", []):
            action = step.get("action")
            opened_before = (chrome.page_ids()
                             if action in {"click", "clickFirst", "fill", "press", "dismiss"}
                             else None)
            try:
                if action == "navigate":
                    chrome.navigate(render(step["url"], context), settle=step.get("settle", 0.6))
                elif action == "fill":
                    chrome.fill(render(step["selector"], context), render(step.get("value", ""), context))
                elif action == "type":
                    # Real keystrokes for masked Angular inputs; see cdp.type_text.
                    chrome.type_text(render(step["selector"], context),
                                     str(render(step.get("value", ""), context)),
                                     float(step.get("delay", 0.03)))
                elif action == "click":
                    chrome.click(render(step["selector"], context))
                elif action == "press":
                    chrome.press(step.get("key", "Enter"), render(step["selector"], context)
                                 if step.get("selector") else None)
                elif action in {"wait", "waitFor"}:
                    if action == "wait":
                        time.sleep(float(step.get("seconds", length_s)))
                    else:
                        if not chrome.wait_for_selector(render(step["selector"], context),
                                                       float(step.get("timeout", 15))):
                            raise CDPError(f"selector never appeared: {step['selector']}")
                elif action == "dismiss":
                    # Terms/disclaimer/cookie modals that block every portal
                    # interaction. Match by selector or by visible text, because
                    # these widgets rarely ship stable ids.
                    selector = step.get("selector")
                    if selector:
                        selector = render(selector, context)
                        if chrome.evaluate("!!document.querySelector(%s)" % json.dumps(selector)):
                            chrome.click(selector)
                            time.sleep(float(step.get("settle", 0.6)))
                    elif step.get("text"):
                        clicked = chrome.evaluate(
                            """(() => {
                              const want = %s.toLowerCase();
                              const nodes = [...document.querySelectorAll('button, a, input[type=button], input[type=submit]')];
                              const hit = nodes.find(n => ((n.innerText || n.value || '').trim().toLowerCase()) === want)
                                       || nodes.find(n => ((n.innerText || n.value || '').trim().toLowerCase()).includes(want));
                              if (!hit) return false;
                              hit.scrollIntoView({block: 'center'});
                              hit.click();
                              return true;
                            })()""" % json.dumps(render(step["text"], context))
                        )
                        if clicked:
                            time.sleep(float(step.get("settle", 0.6)))
                        elif not step.get("optional"):
                            raise CDPError(f"dismiss target not found: {step['text']}")
                elif action == "clickFirst":
                    # Open the first search result (results list -> detail page).
                    selector = render(step["selector"], context)
                    clicked = chrome.evaluate(
                        """(() => {
                          const el = document.querySelector(%s);
                          if (!el) return false;
                          el.scrollIntoView({block: 'center'});
                          el.click();
                          return true;
                        })()""" % json.dumps(selector)
                    )
                    if not clicked and not step.get("optional"):
                        raise CDPError(f"no result to open: {selector}")
                    time.sleep(float(step.get("settle", 1.2)))
                elif action == "extract":
                    break  # extraction happens below
                elif action == "screenshot":
                    if screenshot_path:
                        chrome.screenshot(screenshot_path, full_page=True)
            except CDPError as error:
                if step.get("optional"):
                    continue
                raise error
            if opened_before is not None:
                # A menu option or result link can open the record in a new tab; the
                # rest of the recipe belongs to that tab, not the search page.
                try:
                    switched = chrome.follow_popup(opened_before)
                except CDPError:
                    switched = None
                if switched:
                    followed_tabs.append(switched)
    except CDPError as error:
        failures += 1
        return {
            "status": "stuck" if failures >= breaker else "error",
            "error": str(error),
            "started_utc": started,
            "finished_utc": utc_now(),
            "url": safe_url(chrome),
            "page_text_excerpt": safe_text(chrome),
        }

    try:
        fields = extract_with_js(chrome, adapter.get("extract") or {})
    except CDPError as error:
        return {"status": "error", "error": f"extraction failed: {error}",
                "started_utc": started, "finished_utc": utc_now(), "url": safe_url(chrome),
                "page_text_excerpt": safe_text(chrome)}

    if screenshot_path:
        try:
            chrome.screenshot(screenshot_path, full_page=True)
        except CDPError:
            pass

    missing = [k for k, v in fields.items() if v in (None, "", [])]
    status = "ok" if not missing else ("partial" if len(missing) < len(fields) else "error")
    result = {
        "status": status,
        "fields": fields,
        "missing_fields": missing,
        "started_utc": started,
        "finished_utc": utc_now(),
        "url": safe_url(chrome),
        "screenshot": screenshot_path,
    }
    if followed_tabs:
        # Proof that a popup opened and the recipe continued on it, not the search page.
        result["followed_tab"] = followed_tabs
    if status != "ok":
        # A short page excerpt is usually enough to tell a selector miss from a
        # maintenance banner or a block page, without dumping HTML or PII.
        result["page_text_excerpt"] = safe_text(chrome)
    return result


def safe_url(chrome: Chrome) -> str | None:
    try:
        return chrome.evaluate("location.href")
    except CDPError:
        return None


def safe_text(chrome: Chrome, limit: int = 700) -> str:
    try:
        return (chrome.body_text() or "")[:limit]
    except CDPError:
        return ""


def polite_sleep(rails: dict) -> None:
    low = float(rails.get("min_delay_seconds", 2))
    high = float(rails.get("max_delay_seconds", 4))
    time.sleep(random.uniform(low, max(low, high)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a Minnesota portal lookup recipe")
    parser.add_argument("--adapter", help="adapter id or path (e.g. hennepin_tax)")
    parser.add_argument("--county", help="county name; resolves the tax adapter")
    parser.add_argument("--parcel", action="append", default=[], help="parcel ID (repeatable)")
    parser.add_argument("--address", default="", help="property address")
    parser.add_argument("--entity", default="", help="business/entity name for MNSOS")
    parser.add_argument("--party", action="append", default=[], help="person name (First Last)")
    parser.add_argument("--order-dir", default=None, help="order folder for screenshots/JSON")
    parser.add_argument("--headless", action="store_true", help="run offscreen (tests/CI)")
    parser.add_argument("--headed", action="store_true", help="visible window (default)")
    parser.add_argument("--port", type=int, default=9222)
    parser.add_argument("--binary", default=None, help="path to chrome/edge")
    parser.add_argument("--profile-dir", default=None)
    parser.add_argument("--keep-open", action="store_true", help="leave the browser open afterwards")
    parser.add_argument("--json", action="store_true", help="print JSON only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    adapter_name = args.adapter
    if not adapter_name:
        if args.county:
            adapter_name = f"{args.county.strip().lower().replace(' ', '_')}_tax"
        elif args.entity:
            adapter_name = "mnsos_entities"
        elif args.party:
            adapter_name = "mcro_courts"
        else:
            print("Need --adapter, --county, --entity or --party.", file=sys.stderr)
            return 2

    adapter = load_adapter(adapter_name)
    address_parts = parse_address(args.address)
    context = {
        "parcel_id": args.parcel[0] if args.parcel else "",
        "parcel_id_stripped": re.sub(r"[^0-9A-Za-z]", "", args.parcel[0]) if args.parcel else "",
        "parcel_id_hyphenated": args.parcel[0] if args.parcel else "",
        "address": args.address,
        "entity": args.entity,
        **address_parts,
    }
    if args.party:
        parts = args.party[0].split()
        context["last_name"] = parts[-1] if parts else ""
        context["first_name"] = parts[0] if len(parts) > 1 else ""

    order_dir = args.order_dir
    results_dir = os.path.join(order_dir, "02_public_checks") if order_dir else None
    if results_dir:
        os.makedirs(results_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    shot = os.path.join(results_dir, f"{adapter.get('id', 'check')}-{stamp}.png") if results_dir else None

    if not args.json:
        print(f"→ {adapter.get('id')} ({adapter.get('portal_host')})", file=sys.stderr)
        if adapter.get("verified_utc") is None:
            print("  note: this recipe's selectors are unverified — expect to confirm on first run",
                  file=sys.stderr)

    binary = find_browser(args.binary)
    if not binary:
        print(json.dumps({"status": "stuck",
                          "error": "no Chrome/Edge binary found",
                          "adapter": adapter.get("id")}, indent=2))
        return 4

    rails = DEFAULT_RAILS
    config_path = os.path.join(os.getcwd(), "config", "workspace.local.json")
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as handle:
                rails = json.load(handle).get("rails", rails)
        except (OSError, json.JSONDecodeError):
            pass

    results = []
    exit_code = 0
    targets = [{"parcel_id": p} for p in args.parcel] or [{}]
    if adapter.get("target_kind") == "entity" or args.entity:
        targets = [{"entity": args.entity}]
    if adapter.get("target_kind") == "party" or args.party:
        targets = [{"party": p} for p in args.party] or [{}]

    chrome = Chrome(binary=binary, profile_dir=args.profile_dir, port=args.port,
                    headless=args.headless and not args.headed)
    try:
        chrome.start()
        chrome.attach()
        for index, target in enumerate(targets):
            if index:
                polite_sleep(rails)
            local_context = dict(context)
            local_context.update({k: v for k, v in target.items() if v})
            if "parcel_id" in target:
                local_context["parcel_id"] = target["parcel_id"]
                stripped = re.sub(r"[^0-9A-Za-z]", "", target["parcel_id"])
                local_context["parcel_id_stripped"] = stripped
                local_context["parcel_id_hyphenated"] = target["parcel_id"]
            target_shot = None
            if results_dir:
                target_shot = os.path.join(
                    results_dir, f"{adapter.get('id', 'check')}-{stamp}-{index}.png"
                )
            outcome = run_adapter(chrome, adapter, local_context, target_shot, rails)
            outcome["target"] = local_context.get("parcel_id") or local_context.get("entity") \
                or local_context.get("party")
            outcome["adapter"] = adapter.get("id")
            outcome["portal_host"] = adapter.get("portal_host")
            results.append(outcome)
            if outcome["status"] in {"stuck", "error"}:
                exit_code = 4
                if rails.get("circuit_breaker_failures", 2) <= 1:
                    break
    finally:
        if not args.keep_open:
            chrome.close()

    payload = {"adapter": adapter.get("id"), "checked_utc": utc_now(), "results": results}
    if results_dir:
        out_path = os.path.join(results_dir, f"{adapter.get('id', 'check')}-{stamp}.json")
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        payload["output_json"] = out_path

    print(json.dumps(payload, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
