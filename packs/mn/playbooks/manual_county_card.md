# Manual lookup card — outstate Minnesota counties

80 of Minnesota's 87 counties have no automated adapter yet. That is not a
failure state: it is the normal v1 path outside the metro, and it must be
reported as *manual*, never as *clear*.

## Produce this card for the human

```
MANUAL COUNTY LOOKUP — <County> County, MN
Order: <order_key>   Parcel(s): <parcel_ids or "unknown">
Address: <property_address>

1. Open the county directory and choose <County>:
   https://mn.gov/portal/government/local/counties/
2. On the county site, open Property / Assessor / Auditor-Treasurer →
   Property Tax Search (or "Property Information").
3. Search by parcel ID if you have it, otherwise house number + street name.
4. Record these values and paste them back to me:
   - Owner name of record
   - Taxpayer name and mailing address
   - Tax year and total tax
   - Prior-year delinquent amount (if any) and last payment date
   - Abstract or Torrens (if shown)
   - Any special assessments listed
5. Screenshot the result and drop it in:
   orders/<order_key>/02_public_checks/
```

Then ask **one** follow-up question: *"Want to record this portal so it becomes
automatic next time?"* If yes, follow
`extension/RECORDING_CHECKLIST.md` for that county.

## Rules

- Never invent a county portal URL. `counties.json` has `portal_url: null` for
  these counties on purpose; route through the state directory instead.
- Never report an outstate parcel as "clear" when no lookup happened. The status
  is `manual_pending`, and the Finish handoff says `PARTIAL — <County> tax not
  checked`.
- The county's tax roll is still not a title search, and outstate counties often
  have a separate auditor's site for delinquent lists. Note which one was read.
- If the human pastes a portal URL back, verify it resolves before adding it to
  `counties.json`, then set `needs_recording: true` until a recipe exists.

## Converting a manual county into a recipe

1. Record a real lookup with the helper extension (see the checklist).
2. Save the export as `packs/mn/rpa/adapters/<county>_tax.json`.
3. Fill `verified_utc`, `verification_evidence`, and the `extract` block.
4. Update `counties.json`: `tier: "recipe_unverified"`, `adapter`, `portal_url`,
   `search_by`, and drop `needs_recording`.
5. Run `python3 scripts/validate.py`, then one real lookup to promote it to
   `automated`.
