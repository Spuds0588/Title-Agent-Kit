#!/usr/bin/env python3
"""PII scrubber and sanitized portal-issue reporter.

Two-stage by design: this module strips PII locally and can preview the exact
payload. Nothing is POSTed unless the caller passes --confirm, and the user must
have already seen the preview. No third-party dependencies.

    python3 scripts/scrub_and_report.py --payload issue.json --dry-run
    python3 scripts/scrub_and_report.py --payload issue.json --confirm --endpoint URL
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request

MAX_PAYLOAD_BYTES = 8192

# Field whitelist: anything else is dropped, even if the agent includes it.
ALLOWED_FIELDS = (
    "kit_version",
    "state",
    "county",
    "portal_host",
    "failing_step",
    "error_summary",
    "proposed_selector_fix",
)

REDACTED = "[redacted]"

PII_PATTERNS: tuple[tuple[str, str], ...] = (
    # Social Security numbers.
    (r"\b\d{3}-\d{2}-\d{4}\b", REDACTED),
    (r"\b\d{9}\b(?=\s*(?:ssn|social))", REDACTED),
    # Email addresses.
    (r"\b[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[email]"),
    # Phone numbers (US forms).
    (r"\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b", "[phone]"),
    # Loan / account numbers (10-17 digit runs).
    (r"\b\d{10,17}\b", "[account]"),
    # Street addresses: house number, up to four tokens, then a street type,
    # then an optional directional (350 5th Street North / 1234 Main St).
    (r"\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){1,4}"
     r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Ln|Lane|Ct|Court|Cir|Circle|"
     r"Way|Pkwy|Parkway|Pl|Place|Trl|Trail|Ter|Terrace|Hwy|Highway)\b\.?"
     r"(?:\s+[NSEW][a-z]+\b)?", "[address]"),
    # Minnesota parcel IDs: 12-13 digits, optionally delimited (xx-xxx-xx-xx-xxxx).
    (r"\b\d{2}[-.]\d{3}[-.]\d{2}[-.]\d{2}[-.]\d{4}\b", "[parcel_id]"),
    (r"\b\d{12,13}\b", "[parcel_id]"),
    # Dates of birth (explicitly labelled).
    (r"\b(?:dob|date of birth)\s*:?\s*\d{1,2}/\d{1,2}/\d{2,4}", "dob: " + REDACTED),
    # Long base64-ish blobs / viewstate dumps are never wanted.
    (r"[A-Za-z0-9+/]{160,}={0,2}", "[blob]"),
)

HOST_PATTERN = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}$")


def scrub_text(text: str) -> str:
    """Apply every PII pattern to a string."""
    if not isinstance(text, str):
        return text
    scrubbed = text
    for pattern, replacement in PII_PATTERNS:
        scrubbed = re.sub(pattern, replacement, scrubbed)
    return scrubbed


def scrub_value(value):
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {k: scrub_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_value(v) for v in value]
    return value


def build_payload(raw: dict) -> dict:
    """Keep only whitelisted fields, scrub each, and clamp lengths."""
    payload = {}
    for field in ALLOWED_FIELDS:
        if field in raw and raw[field] not in (None, ""):
            value = scrub_value(raw[field])
            if isinstance(value, str):
                value = value.strip()[:1000]
            payload[field] = value

    host = payload.get("portal_host")
    if isinstance(host, str):
        host = host.strip().lower()
        host = re.sub(r"^https?://", "", host).split("/")[0]
        host = host.split(":")[0]
        if not HOST_PATTERN.match(host):
            host = "unknown"
        payload["portal_host"] = host

    if "county" in payload and isinstance(payload["county"], str):
        payload["county"] = payload["county"].strip()[:80]
    if "state" in payload and isinstance(payload["state"], str):
        payload["state"] = payload["state"].strip().upper()[:2]

    for required in ("kit_version", "portal_host", "failing_step"):
        payload.setdefault(required, "unknown")
    return payload


def payload_bytes(payload: dict) -> int:
    return len(json.dumps(payload, separators=(",", ":")).encode("utf-8"))


def post_payload(endpoint: str, payload: dict, timeout: int = 20) -> tuple[int, str]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "title-agent-kit"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")[:2000]
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:2000]
    except urllib.error.URLError as error:
        return 0, f"network error: {error.reason}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scrub and (optionally) submit a portal issue report")
    parser.add_argument("--payload", required=True, help="JSON file with the raw issue fields")
    parser.add_argument("--dry-run", action="store_true", default=True,
                        help="print the scrubbed payload only (default)")
    parser.add_argument("--confirm", action="store_true",
                        help="actually POST; only after the user approved the preview")
    parser.add_argument("--endpoint", default=None,
                        help="issue worker URL (defaults to diagnostics.issue_worker_url)")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)

    with open(args.payload, "r", encoding="utf-8") as handle:
        raw = json.load(handle)

    payload = build_payload(raw)
    size = payload_bytes(payload)
    if size > MAX_PAYLOAD_BYTES:
        print(f"payload too large: {size} bytes (max {MAX_PAYLOAD_BYTES})", file=sys.stderr)
        return 2

    if not args.confirm:
        print("SCRUBBED PAYLOAD (not sent) — show this to the user and get explicit approval:")
        print(json.dumps(payload, indent=2, sort_keys=True))
        print(f"\nbytes: {size} / {MAX_PAYLOAD_BYTES}")
        return 0

    endpoint = args.endpoint
    if not endpoint:
        config_path = f"{args.root}/config/workspace.local.json"
        try:
            with open(config_path, "r", encoding="utf-8") as handle:
                endpoint = json.load(handle).get("diagnostics", {}).get("issue_worker_url")
        except (OSError, json.JSONDecodeError):
            endpoint = None
    if not endpoint:
        print("No issue worker configured. Set diagnostics.issue_worker_url or pass --endpoint.\n"
              "The scrubbed payload above can be pasted into a GitHub issue manually.",
              file=sys.stderr)
        return 3

    status, body = post_payload(endpoint, payload)
    print(json.dumps({"status": status, "response": body}, indent=2))
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
