#!/usr/bin/env python3
"""Deterministic order state for Title Agent Kit.

Handles idempotent order keys, per-order folders, check recording, run
snapshots, "changes since last check" diffs, follow-up tracking and the
standard Finish-handoff summary. Standard library only; no LLM involved, so
every behavior here is testable and repeatable.

    python3 scripts/state_manager.py init      --order order.json [--root DIR]
    python3 scripts/state_manager.py record    --key K --check county_tax --status ok \
                                               --data parsed.json --artifact 02_public_checks/x.pdf \
                                               --data-as-of 2026-12-04 --portal URL
    python3 scripts/state_manager.py flag      --key K --code OWNER_MISMATCH --message "..." \
                                               --severity high --evidence path --source-url URL
    python3 scripts/state_manager.py snapshot  --key K
    python3 scripts/state_manager.py diff      --key K
    python3 scripts/state_manager.py summary   --key K
    python3 scripts/state_manager.py set-followup --key K --defect-id tax-delinquent \
                                               --next-date 2026-12-11 --channel email
    python3 scripts/state_manager.py followups [--due] [--date YYYY-MM-DD]
    python3 scripts/state_manager.py list
    python3 scripts/state_manager.py status    --key K
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import date, datetime, timezone

SCHEMA_VERSION = 1
KIT_VERSION = "1.0.0"

DISCLAIMER = (
    "AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL "
    "OPINION. VERIFY ALL PUBLIC RECORDS DIRECTLY BEFORE CLOSING OR INSURING."
)

CHECKS = ("county_tax", "mcro", "mnsos")
CHECK_STATUSES = ("ok", "partial", "stuck", "skipped", "error")
SEVERITIES = ("info", "low", "medium", "high", "critical")

# Leaf keys that always change on their own and must never appear as
# "changes since last check".
VOLATILE_KEYS = {"updated_utc", "created_utc", "last_checked_utc", "runs", "handoffs"}

ADDRESS_ABBREVIATIONS = {
    "street": "st",
    "avenue": "ave",
    "av": "ave",
    "boulevard": "blvd",
    "drive": "dr",
    "road": "rd",
    "lane": "ln",
    "court": "ct",
    "circle": "cir",
    "parkway": "pkwy",
    "place": "pl",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
    "northeast": "ne",
    "northwest": "nw",
    "southeast": "se",
    "southwest": "sw",
    "apartment": "apt",
    "unit": "unit",
    "suite": "ste",
    "highway": "hwy",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slugify(value: str, max_length: int = 48) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return text[:max_length].strip("-") or "unknown"


def normalize_address(address: str) -> str:
    """Collapse an address to a comparison key.

    Public records spell addresses differently than order sheets ("350 5TH ST N"
    vs "350 5th Street North"), so keys must not depend on spelling.
    """
    text = (address or "").lower()
    text = re.sub(r"[.,#]", " ", text)
    words = []
    for word in text.split():
        words.append(ADDRESS_ABBREVIATIONS.get(word, word))
    return " ".join(words)


def normalize_name(name: str) -> str:
    text = (name or "").lower()
    text = re.sub(r"\b(llc|l\.l\.c|inc|incorporated|corp|corporation|co|company|lp|llp|trust|trustee|estate|et al)\b", " ", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return " ".join(text.split())


def order_key(order: dict) -> str:
    """Deterministic key: order_id first, else county + normalized address."""
    order_id = str(order.get("order_id") or "").strip()
    if order_id:
        return slugify(order_id)
    county = slugify(str(order.get("county") or "unknown-county"), 24)
    address = normalize_address(str(order.get("property_address") or ""))
    if address:
        digest = hashlib.sha1(address.encode("utf-8")).hexdigest()[:6]
        return f"{county}-{slugify(address, 40)}-{digest}"
    # Nothing usable: hash the whole payload so the same bad input at least
    # stays in one folder instead of scattering duplicates.
    digest = hashlib.sha1(json.dumps(order, sort_keys=True).encode("utf-8")).hexdigest()[:8]
    return f"unkeyed-{digest}"


def read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=False)
        handle.write("\n")
    os.replace(tmp, path)


def config_orders_dir(root: str) -> str:
    config_path = os.path.join(root, "config", "workspace.local.json")
    if os.path.isfile(config_path):
        try:
            config = read_json(config_path)
            configured = config.get("paths", {}).get("active_orders_dir")
            if configured:
                return configured if os.path.isabs(configured) else os.path.join(root, configured)
        except (json.JSONDecodeError, OSError):
            pass
    return os.path.join(root, "orders")


class OrderStore:
    def __init__(self, root: str = ".", orders_dir: str | None = None):
        self.root = os.path.abspath(root)
        self.orders_dir = os.path.abspath(orders_dir) if orders_dir else config_orders_dir(self.root)

    # -- paths ---------------------------------------------------------
    def order_dir(self, key: str) -> str:
        return os.path.join(self.orders_dir, key)

    def state_path(self, key: str) -> str:
        return os.path.join(self.order_dir(key), "order_state.json")

    def exists(self, key: str) -> bool:
        return os.path.isfile(self.state_path(key))

    def load(self, key: str) -> dict:
        if not self.exists(key):
            raise SystemExit(f"No such order: {key} (looked in {self.order_dir(key)})")
        return read_json(self.state_path(key))

    def save(self, state: dict) -> str:
        state["updated_utc"] = utc_now()
        path = self.state_path(state["order_key"])
        write_json(path, state)
        return path

    # -- audit ---------------------------------------------------------
    def audit(self, key: str, event: str, **fields) -> None:
        path = os.path.join(self.order_dir(key), "logs", "audit.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        entry = {"ts_utc": utc_now(), "event": event}
        entry.update(fields)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")

    # -- lifecycle -----------------------------------------------------
    def init(self, order: dict, force: bool = False) -> tuple[dict, bool]:
        key = order_key(order)
        existing = self.exists(key)
        if existing and not force:
            state = self.load(key)
            state["order"].update({k: v for k, v in order.items() if v not in (None, "", [], {})})
            self.save(state)
            self.audit(key, "init_existing", order_id=order.get("order_id"))
            return state, False

        now = utc_now()
        state = {
            "schema_version": SCHEMA_VERSION,
            "order_key": key,
            "created_utc": now,
            "updated_utc": now,
            "kit_version": KIT_VERSION,
            "order": {
                "order_id": order.get("order_id"),
                "property_address": order.get("property_address"),
                "county": order.get("county"),
                "state": order.get("state", "MN"),
                "parcel_ids": order.get("parcel_ids") or [],
                "sellers": order.get("sellers") or [],
                "buyers": order.get("buyers") or [],
                "lender_or_hoa_notes": order.get("lender_or_hoa_notes"),
            },
            "runs": [],
            "checks": {},
            "flags": [],
            "followups": [],
            "handoffs": [],
            "notes": [],
        }
        for sub in ("01_intake", "02_public_checks", "runs", "logs"):
            os.makedirs(os.path.join(self.order_dir(key), sub), exist_ok=True)
        self.save(state)
        self.audit(key, "init_created", order_id=order.get("order_id"))
        return state, True

    # -- checks --------------------------------------------------------
    def record_check(
        self,
        key: str,
        check: str,
        status: str,
        data: dict | None = None,
        artifacts: list[str] | None = None,
        data_as_of: str | None = None,
        portal: str | None = None,
        note: str | None = None,
        parcel_id: str | None = None,
    ) -> dict:
        if check not in CHECKS:
            raise SystemExit(f"Unknown check '{check}'. Expected one of {', '.join(CHECKS)}.")
        if status not in CHECK_STATUSES:
            raise SystemExit(f"Unknown status '{status}'. Expected one of {', '.join(CHECK_STATUSES)}.")
        state = self.load(key)
        bucket = state["checks"].setdefault(check, {})
        parcel = parcel_id or (state["order"].get("parcel_ids") or ["_order_"])[0]
        entry = bucket.setdefault(parcel, {})
        entry.update(
            {
                "status": status,
                "portal": portal,
                "data_as_of": data_as_of,
                "checked_utc": utc_now(),
                "note": note,
                "data": data or {},
                "artifacts": artifacts or [],
            }
        )
        self.save(state)
        self.audit(key, "check_recorded", check=check, status=status, parcel_id=parcel, portal=portal)
        return state

    def add_flag(
        self,
        key: str,
        code: str,
        message: str,
        severity: str = "medium",
        evidence: str | None = None,
        source_url: str | None = None,
        parcel_id: str | None = None,
    ) -> dict:
        if severity not in SEVERITIES:
            raise SystemExit(f"Unknown severity '{severity}'. Expected one of {', '.join(SEVERITIES)}.")
        state = self.load(key)
        flags = state.setdefault("flags", [])
        for flag in flags:
            if flag["code"] == code and flag.get("parcel_id") == parcel_id:
                flag.update({"message": message, "severity": severity,
                             "evidence": evidence, "source_url": source_url,
                             "updated_utc": utc_now()})
                break
        else:
            flags.append(
                {
                    "code": code,
                    "message": message,
                    "severity": severity,
                    "evidence": evidence,
                    "source_url": source_url,
                    "parcel_id": parcel_id,
                    "raised_utc": utc_now(),
                }
            )
        self.save(state)
        self.audit(key, "flag_raised", code=code, severity=severity)
        return state

    def clear_flag(self, key: str, code: str, parcel_id: str | None = None) -> dict:
        state = self.load(key)
        before = len(state.get("flags", []))
        state["flags"] = [
            f for f in state.get("flags", [])
            if not (f["code"] == code and f.get("parcel_id") == parcel_id)
        ]
        self.save(state)
        self.audit(key, "flag_cleared", code=code, removed=before - len(state["flags"]))
        return state

    # -- runs & diffs --------------------------------------------------
    def snapshot(self, key: str, reason: str = "pre-rerun") -> str:
        state = self.load(key)
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = os.path.join(self.order_dir(key), "runs", run_id)
        if os.path.exists(target):
            run_id = run_id + "-1"
            target = os.path.join(self.order_dir(key), "runs", run_id)
        os.makedirs(target, exist_ok=True)
        frozen = json.loads(json.dumps(state))
        frozen["runs"] = []
        write_json(os.path.join(target, "order_state.json"), frozen)
        summary_src = os.path.join(self.order_dir(key), "precheck_summary.md")
        if os.path.isfile(summary_src):
            shutil.copy2(summary_src, os.path.join(target, "precheck_summary.md"))
        state.setdefault("runs", []).append({"run_id": run_id, "reason": reason, "snapshot_utc": utc_now()})
        self.save(state)
        self.audit(key, "snapshot", run_id=run_id, reason=reason)
        return run_id

    def latest_snapshot_state(self, key: str) -> dict | None:
        runs_dir = os.path.join(self.order_dir(key), "runs")
        if not os.path.isdir(runs_dir):
            return None
        for name in sorted(os.listdir(runs_dir), reverse=True):
            path = os.path.join(runs_dir, name, "order_state.json")
            if os.path.isfile(path):
                return read_json(path)
        return None

    @staticmethod
    def _flatten(value, prefix="") -> dict:
        """Flatten state into leaf paths, one path per record in a record list.

        Lists of records (`flags`, `checks`, `sellers`) diff per item, so
        "Changes Since Last Check" can say *which* parcel or flag moved instead of
        dumping a whole list as before/after. Volatile keys are skipped at every
        depth, since only the top level was filtered before.
        """
        flat = {}
        if isinstance(value, dict):
            for k, v in value.items():
                if k in VOLATILE_KEYS:
                    continue
                flat.update(OrderStore._flatten(v, f"{prefix}.{k}" if prefix else k))
        elif isinstance(value, list):
            if all(isinstance(item, dict) for item in value):
                for index, item in enumerate(value):
                    flat.update(OrderStore._flatten(item, f"{prefix}[{index}]"))
            else:
                flat[prefix] = value
        else:
            flat[prefix] = value
        return flat

    def diff(self, key: str) -> list[dict]:
        state = self.load(key)
        previous = self.latest_snapshot_state(key)
        if previous is None:
            return []
        changes = []
        before = self._flatten({k: v for k, v in previous.items() if k not in VOLATILE_KEYS})
        after = self._flatten({k: v for k, v in state.items() if k not in VOLATILE_KEYS})
        for path in sorted(set(before) | set(after)):
            old, new = before.get(path), after.get(path)
            if old != new:
                changes.append({"field": path, "before": old, "after": new})
        self.audit(key, "diff", changes=len(changes))
        return changes

    # -- follow-ups ----------------------------------------------------
    def set_followup(
        self,
        key: str,
        defect_id: str,
        next_date: str,
        channel: str = "email",
        subject: str | None = None,
        recipients: list[str] | None = None,
        status: str = "drafted",
    ) -> dict:
        state = self.load(key)
        followups = state.setdefault("followups", [])
        for item in followups:
            if item["defect_id"] == defect_id:
                item.update({"next_followup_date": next_date, "channel": channel,
                             "subject": subject, "recipients": recipients or [],
                             "status": status, "updated_utc": utc_now()})
                break
        else:
            followups.append(
                {
                    "defect_id": defect_id,
                    "next_followup_date": next_date,
                    "channel": channel,
                    "subject": subject,
                    "recipients": recipients or [],
                    "status": status,
                    "created_utc": utc_now(),
                }
            )
        self.save(state)
        self.audit(key, "followup_set", defect_id=defect_id, next_date=next_date)
        return state

    def due_followups(self, today: str | None = None) -> list[dict]:
        today = today or date.today().isoformat()
        due = []
        if not os.path.isdir(self.orders_dir):
            return due
        for key in sorted(os.listdir(self.orders_dir)):
            if not self.exists(key):
                continue
            state = self.load(key)
            for item in state.get("followups", []):
                if item.get("status") in ("sent", "closed"):
                    continue
                when = item.get("next_followup_date")
                if when and when <= today:
                    due.append({"order_key": key, **item})
        due.sort(key=lambda item: (item.get("next_followup_date") or "", item["order_key"]))
        return due

    # -- reporting -----------------------------------------------------
    def status(self, key: str) -> dict:
        state = self.load(key)
        parcels = state["order"].get("parcel_ids") or []
        summary = {}
        for check in CHECKS:
            entries = state.get("checks", {}).get(check, {})
            summary[check] = {
                "parcels_checked": len(entries),
                "parcels_expected": len(parcels) or 1,
                "statuses": sorted({v.get("status", "error") for v in entries.values()}),
            }
        summary["flags"] = len(state.get("flags", []))
        summary["followups_due_or_drafted"] = len(
            [f for f in state.get("followups", []) if f.get("status") not in ("sent", "closed")]
        )
        return summary

    def render_summary(self, key: str, today: str | None = None) -> str:
        state = self.load(key)
        order = state["order"]
        lines: list[str] = []
        add = lines.append
        add(f"# Pre-Check Report — {order.get('property_address') or key}")
        add("")
        add(f"- **Order key:** `{key}`")
        add(f"- **Order ID:** {order.get('order_id') or '(none given)'}")
        add(f"- **County / State:** {order.get('county') or '?'}, {order.get('state') or 'MN'}")
        parcels = order.get("parcel_ids") or []
        add(f"- **Parcel(s):** {', '.join(parcels) if parcels else '(none given)'}")
        sellers = [s.get("name") if isinstance(s, dict) else str(s) for s in order.get("sellers") or []]
        buyers = [b.get("name") if isinstance(b, dict) else str(b) for b in order.get("buyers") or []]
        add(f"- **Sellers:** {', '.join(filter(None, sellers)) or '(none given)'}")
        add(f"- **Buyers:** {', '.join(filter(None, buyers)) or '(none given)'}")
        add(f"- **Report generated:** {utc_now()}")
        add("")

        changes = self.diff(key)
        add("## Changes Since Last Check")
        add("")
        if changes:
            for change in changes[:60]:
                add(f"- `{change['field']}`: {change['before']!r} → {change['after']!r}")
            if len(changes) > 60:
                add(f"- …and {len(changes) - 60} more")
        else:
            add("- None (first run, or no change since the last snapshot).")
        add("")

        add("## Cleared Checks")
        add("")
        cleared, unchecked = [], []
        for check in CHECKS:
            entries = state.get("checks", {}).get(check, {})
            if not entries:
                unchecked.append(f"`{check}` — not run")
                continue
            for parcel, entry in entries.items():
                mark = "OK" if entry.get("status") == "ok" else entry.get("status", "error").upper()
                detail = entry.get("note") or ""
                add(f"- **{check}** · parcel `{parcel}` · {mark} · data as of "
                    f"{entry.get('data_as_of') or 'unknown'} {('— ' + detail) if detail else ''}".rstrip())
                if entry.get("status") == "ok":
                    cleared.append(f"{check}/{parcel}")
        for item in unchecked:
            add(f"- {item}")
        add("")

        add("## Red Flags / Pre-Check Alerts")
        add("")
        flags = state.get("flags", [])
        if flags:
            order_map = {s: i for i, s in enumerate(["critical", "high", "medium", "low", "info"])}
            for flag in sorted(flags, key=lambda f: order_map.get(f.get("severity"), 9)):
                evidence = flag.get("evidence") or "(no artifact saved)"
                add(f"- **[{flag.get('severity', 'medium').upper()}] {flag['code']}** — {flag['message']}")
                add(f"  - Evidence: `{evidence}`")
                if flag.get("source_url"):
                    add(f"  - Source: {flag['source_url']}")
        else:
            add("- None identified.")
        add("")

        add("## Saved Artifacts")
        add("")
        artifacts = []
        for check, parcels in state.get("checks", {}).items():
            for entry in parcels.values():
                artifacts.extend(entry.get("artifacts") or [])
        if artifacts:
            for artifact in sorted(set(artifacts)):
                add(f"- `{artifact}`")
        else:
            add("- None yet.")
        add("")

        add("## Next Steps")
        add("")
        followups = state.get("followups", [])
        if followups:
            for item in followups:
                add(f"- {item['defect_id']}: {item.get('status', 'drafted')} · "
                    f"next follow-up {item.get('next_followup_date') or '(unset)'} · "
                    f"via {item.get('channel', 'email')}")
        else:
            add("- No outreach drafted yet. Run `skills/defect-outreach/SKILL.md` for each alert.")
        add("")
        add("---")
        add("")
        add(f"> **{DISCLAIMER}**")
        add("")
        return "\n".join(lines)

    def write_summary(self, key: str) -> str:
        path = os.path.join(self.order_dir(key), "precheck_summary.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self.render_summary(key))
        self.audit(key, "summary_written")
        return path

    def list_orders(self) -> list[str]:
        if not os.path.isdir(self.orders_dir):
            return []
        return sorted(k for k in os.listdir(self.orders_dir) if self.exists(k))


# -- CLI ----------------------------------------------------------------

def _load_order_arg(value: str) -> dict:
    if value == "-":
        return json.load(sys.stdin)
    return read_json(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Title Agent Kit order state manager")
    parser.add_argument("--root", default=".", help="kit root (default: current directory)")
    parser.add_argument("--orders-dir", default=None, help="override orders directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create or update an order folder")
    p.add_argument("--order", required=True, help="order JSON file, or - for stdin")
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("record", help="record a check result")
    p.add_argument("--key", required=True)
    p.add_argument("--check", required=True, choices=CHECKS)
    p.add_argument("--status", required=True, choices=CHECK_STATUSES)
    p.add_argument("--data", default=None, help="JSON file with extracted fields")
    p.add_argument("--artifact", action="append", default=[], help="artifact path (repeatable)")
    p.add_argument("--data-as-of", default=None)
    p.add_argument("--portal", default=None)
    p.add_argument("--note", default=None)
    p.add_argument("--parcel-id", default=None)

    p = sub.add_parser("flag", help="raise or update a pre-check flag")
    p.add_argument("--key", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--message", required=True)
    p.add_argument("--severity", default="medium", choices=SEVERITIES)
    p.add_argument("--evidence", default=None)
    p.add_argument("--source-url", default=None)
    p.add_argument("--parcel-id", default=None)

    p = sub.add_parser("clear-flag", help="remove a flag")
    p.add_argument("--key", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--parcel-id", default=None)

    p = sub.add_parser("snapshot", help="freeze current state before a re-run")
    p.add_argument("--key", required=True)
    p.add_argument("--reason", default="pre-rerun")

    p = sub.add_parser("diff", help="changes since the latest snapshot")
    p.add_argument("--key", required=True)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("summary", help="write precheck_summary.md")
    p.add_argument("--key", required=True)

    p = sub.add_parser("set-followup", help="track an outreach follow-up")
    p.add_argument("--key", required=True)
    p.add_argument("--defect-id", required=True)
    p.add_argument("--next-date", required=True)
    p.add_argument("--channel", default="email")
    p.add_argument("--subject", default=None)
    p.add_argument("--recipient", action="append", default=[])
    p.add_argument("--status", default="drafted",
                   choices=["drafted", "ready", "sent", "closed"])

    p = sub.add_parser("followups", help="list follow-ups")
    p.add_argument("--due", action="store_true", help="only those due today or earlier")
    p.add_argument("--date", default=None, help="treat this date as today (YYYY-MM-DD)")

    p = sub.add_parser("status", help="machine-readable status for an order")
    p.add_argument("--key", required=True)

    sub.add_parser("list", help="list order keys")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = OrderStore(args.root, args.orders_dir)

    if args.command == "init":
        state, created = store.init(_load_order_arg(args.order), force=args.force)
        print(json.dumps({"order_key": state["order_key"],
                          "path": store.order_dir(state["order_key"]),
                          "created": created}, indent=2))
        return 0

    if args.command == "record":
        data = read_json(args.data) if args.data else {}
        store.record_check(args.key, args.check, args.status, data=data,
                           artifacts=args.artifact, data_as_of=args.data_as_of,
                           portal=args.portal, note=args.note, parcel_id=args.parcel_id)
        print(json.dumps({"recorded": args.check, "order_key": args.key, "status": args.status}, indent=2))
        return 0

    if args.command == "flag":
        store.add_flag(args.key, args.code, args.message, args.severity,
                       args.evidence, args.source_url, args.parcel_id)
        print(json.dumps({"flagged": args.code, "order_key": args.key}, indent=2))
        return 0

    if args.command == "clear-flag":
        store.clear_flag(args.key, args.code, args.parcel_id)
        print(json.dumps({"cleared": args.code, "order_key": args.key}, indent=2))
        return 0

    if args.command == "snapshot":
        run_id = store.snapshot(args.key, args.reason)
        print(json.dumps({"snapshot": run_id, "order_key": args.key}, indent=2))
        return 0

    if args.command == "diff":
        changes = store.diff(args.key)
        if args.json:
            print(json.dumps(changes, indent=2))
        elif not changes:
            print("No changes since the last snapshot (or no snapshot exists yet).")
        else:
            for change in changes:
                print(f"{change['field']}: {change['before']!r} -> {change['after']!r}")
        return 0

    if args.command == "summary":
        print(store.write_summary(args.key))
        return 0

    if args.command == "set-followup":
        store.set_followup(args.key, args.defect_id, args.next_date, args.channel,
                           args.subject, args.recipient, args.status)
        print(json.dumps({"followup": args.defect_id, "next_date": args.next_date}, indent=2))
        return 0

    if args.command == "followups":
        due = store.due_followups(args.date)
        if not args.due:
            # Show all open follow-ups when not filtered.
            all_open = []
            for key in store.list_orders():
                state = store.load(key)
                for item in state.get("followups", []):
                    if item.get("status") not in ("sent", "closed"):
                        all_open.append({"order_key": key, **item})
            due = all_open
        print(json.dumps(due, indent=2))
        return 0

    if args.command == "status":
        print(json.dumps(store.status(args.key), indent=2))
        return 0

    if args.command == "list":
        print(json.dumps(store.list_orders(), indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
