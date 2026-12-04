# Contributing

The most valuable contribution is not code. It is **one recorded portal
session** — two minutes in your browser that turns a manual county into an
automated one. See `extension/RECORDING_CHECKLIST.md`.

## Ground rules

1. **Never commit client data.** No addresses, parcel IDs, party names, or
   screenshots of real files. Verify against public landmarks only (city halls,
   courthouses, government centers).
2. **Never guess a portal URL or selector.** Leave it `null`, set
   `needs_recording: true`, and let a recording fill it in.
3. **Never report unverified coverage as automation.** `recipe_unverified` and
   `manual` are honest states; `automated` requires a completed lookup that
   produced correct values, with `verified_utc` and `verification_evidence` set.
4. **The disclaimer stays.** Every report, skill, and pack keeps
   `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION.`
5. **No paid sources.** Nothing that requires a subscription, a purchase, or a
   payment method. RecordEASE, title plants, and document purchases are out.
6. **No CDN scripts** on any page that decodes a payload. Vendor it.
7. **PII hard-delete policy.** If an issue or PR contains consumer PII, delete it
   — do not edit it out. GitHub keeps public edit history.

## Develop

```bash
python3 -m unittest discover -s tests -v   # full suite, ~5 s with Chrome
python3 scripts/validate.py                # config, counties, adapters, manifest
node --check extension/content.js          # JS syntax
```

Python 3.10+ standard library only. No new dependencies without a very good
reason; the kit ships as a zip to non-developers.

## Add or fix a county adapter

1. Record the portal (extension → Start → do the lookup → Stop → Download JSON).
2. Save as `packs/mn/rpa/adapters/<county>_tax.json`.
3. Fill `extract` from the labels printed on the results page:

```json
"extract": {
  "strategy": "labeled_lines",
  "labels": { "owner_name": "Owner name", "total_tax": "Total Tax" }
}
```

   Strategies: `labeled_lines` (default, most durable), `css` (explicit
   selectors), `regex` (last resort), `table_rows` (result lists).
4. Set `verified_utc` (ISO) and `verification_evidence` (which landmark parcel
   you used, and what you saw).
5. Update `packs/mn/counties.json`: `tier`, `adapter`, `portal_url`, `search_by`,
   `evidence_notes`, and drop `needs_recording`.
6. `python3 scripts/validate.py` must be clean.
7. One real run to promote to `automated`:

```bash
python3 packs/mn/rpa/runner.py --county <County> --parcel <landmark> --headed --json
```

Step semantics available to recipes: `navigate`, `fill`, `click`, `clickFirst`,
`press`, `wait`, `waitFor`, `dismiss` (selector or visible text), `extract`,
`screenshot`. `{{parcel_id}}`, `{{parcel_id_stripped}}`, `{{address}}`,
`{{house_number}}`, `{{street}}`, `{{entity}}`, `{{last_name}}`,
`{{first_name}}` are interpolated by both the Python runner and the extension.

## Add a state pack

Copy `packs/_template/` to `packs/<state>/`, follow the questions in its
`PACK.md`, add `counties.json`, write playbooks, and only then consider
automation. `config/workspace.schema.json` currently pins `primary_state` to
`MN`; adding a state means adding it to that enum and to `validate.py`'s
`STATE_NAMES`.

## Pull requests

- One county or one fix per PR. A PR that changes the engine and five adapters
  cannot be reviewed.
- Say **how you verified**: which landmark, which date, what you saw.
- Keep `TODO.md` and `HISTORY.md` current — move items between them, and put new
  findings (a modal, a redirect, a maintenance banner) into `HISTORY.md` so the
  next person does not rediscover them.
- CI must pass: `validate.py`, the test suite, JS/Python syntax, the disclaimer
  check, the no-CDN check, and the secret scan.

## Reporting a broken portal

Use the kit itself (`skills/report-portal-issue/SKILL.md`), or open an issue with
only: kit version, state, county, portal host, failing step, error summary. No
screenshots, no URLs with IDs in them, no data.
