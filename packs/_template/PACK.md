# `<STATE>` Pack Template (`packs/<state>/`)

> `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION. VERIFY ALL PUBLIC RECORDS DIRECTLY BEFORE CLOSING OR INSURING.`

Copy this folder to `packs/<state>/` to start a new state. Keep it small — a new
state should ship as *manual lookup cards plus playbooks* first, automation
second, so nobody mistakes a scaffold for coverage.

## Files a pack must have

| File | Purpose |
| :--- | :--- |
| `PACK.md` | state-specific rules, caveats, and flag codes (this file) |
| `<state>/counties.json` | county registry: portal URL, search inputs, adapter, tier |
| `playbooks/<topic>.md` | human/agent readable steps for one portal |
| `rpa/adapters/<name>.json` | optional deterministic recipe (see `packs/mn/rpa/`) |

## Questions `PACK.md` must answer

1. **Where are taxes and parcel data?** County office, statewide portal, vendor.
2. **What does the state's land system look like?** Recording acts, abstract vs
   Torrens, or the state's equivalent. What must never be inferred from tax data?
3. **Where are court records?** Court portal, free or paid, coverage gaps.
4. **Where is entity standing?** Secretary of State search.
5. **What is free?** Anything paid is out of scope and must be labelled as such.
6. **What local nuance bites?** City assessments, transfer taxes, special
   districts, state-specific disclosure regimes.
7. **Flag codes.** Reuse the `mn` codes where the meaning is identical; add
   state-only codes with a `<STATE>_` prefix.

## counties.json entry shape

```json
{
  "name": "Example",
  "state": "XX",
  "tier": "manual | recipe_unverified | automated",
  "portal_url": "https://...",
  "search_by": ["parcel", "address"],
  "portal_vendor": "Beacon | GCS | Esri | Aumentum | unknown",
  "adapter": "example_tax.json",
  "data_as_of_hint": "where the page shows its freshness",
  "evidence_notes": "what was verified, on what date, on which landmark",
  "lookup_hint": "one line a human can follow",
  "needs_recording": true
}
```

## Rules for contributors

- Never guess a portal URL or selector. Mark it `null` and set
  `needs_recording: true`.
- Verify against a **zero-PII public landmark** (a city hall, courthouse, or
  government center), never a client file. Record the PID/address you used in
  `evidence_notes`.
- A recipe only becomes `automated` after a full lookup produced correct values.
- Keep the disclaimer and the "not a title search" guardrail intact in every
  state. They are not jurisdiction-specific.
