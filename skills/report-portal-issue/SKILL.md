# Skill: report-portal-issue

When a portal's selectors break, offer to report it — anonymously, with the
human's explicit approval, and with no client data.

## Build the minimal payload

Allowed fields only:

```json
{
  "kit_version": "1.0.0",
  "state": "MN",
  "county": "Anoka",
  "portal_host": "prtpublicweb.co.anoka.mn.us",
  "failing_step": "click #btSearch returned maintenance banner",
  "error_summary": "Page displayed 'The System is currently unavailable due to maintenance'",
  "proposed_selector_fix": "optional, only if you actually know it"
}
```

Rules:

- `portal_host` is a hostname only — no path, no query, no PID.
- `failing_step` names the action and selector. Selectors are public.
- `error_summary` describes the failure. Scrub names, addresses, parcel IDs.
- **Never** include screenshots, DOM dumps, order keys, addresses, party names,
  parcel IDs, or file paths under `orders/`.

## Two-stage scrub and confirm

```bash
python3 app/scripts/scrub_and_report.py --payload /tmp/issue.json --dry-run
```

Show the **exact** printed JSON in chat. Then ask:

> Submit this anonymous report? Reply "yes, submit" and I will post it.

Only after a clear yes:

```bash
python3 app/scripts/scrub_and_report.py --payload /tmp/issue.json --confirm
```

If `diagnostics.issue_worker_url` is empty, do not invent one. Say the relay is
not configured, and offer the payload for manual paste into a GitHub issue.

## After a report

1. Record the failure locally so the next run does not repeat it:
   `state_manager.py flag --code PORTAL_BROKEN --message "…" --severity low`.
2. Tell the human what still needs to be checked by hand.
3. If they want automation back, point at `extension/RECORDING_CHECKLIST.md` —
   a recorded session is usually faster than waiting for a fix.

## Guardrails

- One report per portal per day. Duplicate reports are noise on a volunteer
  repo.
- Never report a portal as "broken" when the real cause was a CAPTCHA, a login
  wall, or the human closing the window. Those are Stuck states, not bugs.
- Never include anything you would not paste into a public issue yourself.
