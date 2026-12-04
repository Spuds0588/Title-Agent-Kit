# Skill: precheck-mn

Runs the free Minnesota checks for one order, sequentially and politely, then
writes an evidence-backed report.

Read `packs/mn/PACK.md` first. Every output carries:

> `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION. VERIFY ALL PUBLIC RECORDS DIRECTLY BEFORE CLOSING OR INSURING.`

## Order of operations

1. **County tax, parcel 1** → save artifacts → record
2. **County tax, parcel 2..n** (same portal, sequential, 2–4 s apart)
3. **Delinquency page** (Hennepin has a separate one — do not skip)
4. **MNSOS** for each entity party (seller and buyer)
5. **MCRO** for each person party + business name party
6. **Cross-checks** against intake
7. **Snapshot → summary → Finish handoff**

Never parallelise. Never batch multiple parcels into one request.

## Per-county execution

```bash
python3 app/packs/mn/rpa/runner.py --county <County> --parcel <PID> \
  --address "<address>" --order-dir orders/<key> --headed --json
```

Interpret the result:

| Runner `status` | What you do |
|---|---|
| `ok` | record the check, save artifacts, continue |
| `partial` | record as `partial`, list `missing_fields` in the report |
| `stuck` / `error` | circuit breaker: stop that portal, emit a Stuck handoff |
| process exit 4 | at least one check stuck — never report an all-clear |

If `counties.json` shows `tier: "manual"`, skip the runner entirely and produce
`packs/mn/playbooks/manual_county_card.md` for that county.

`tier: "recipe_unverified"` means: run it, but if a `waitFor`/selector misses,
that is expected on first use — emit a Stuck handoff offering to record the
portal, and mark the check `stuck` (never `ok`).

## Recording results

```bash
python3 app/scripts/state_manager.py record --key <key> --check county_tax \
  --status ok --parcel-id <PID> --data /tmp/parsed.json \
  --artifact 02_public_checks/<adapter>-<ts>.png \
  --data-as-of "<what the portal printed>" --portal "<url>"
```

`--data-as-of` is not optional theatre: copy the portal's own freshness string
(Hennepin: "updated daily ~9:15pm CT"; Beacon: "Last Data Upload …"; Anoka:
"Data Current as of …"). If the portal shows none, write the retrieval timestamp
and say "no freshness timestamp published".

## Cross-checks (all in Python, no portal needed)

- `OWNER_MISMATCH` — normalize both names (strip LLC/INC/TRUST, punctuation,
  case) and compare surname or entity root. A nickname difference is not a
  mismatch; a different surname is.
- `TAX_DELINQUENT` — prior-year amount > 0, or an installment past its due date.
- `PENALTY_ACCRUING` — non-zero penalty/interest line.
- `MULTIPLE_PARCELS` — more than one PID, or Abstract and Torrens parcels mixed.
- `LAND_SYSTEM_UNKNOWN`, `TORRENS_EXAMINER_AWARENESS`.
- `MUNICIPAL_ASSESSMENT_CHECK_REQUIRED` — municipality in
  `rails.municipal_assessment_cities`, or any city with a separate assessment
  roll.
- `ENTITY_INACTIVE`, `ENTITY_NOT_FOUND`, `MCRO_MATCH_REVIEW`,
  `MCRO_COMMON_NAME_CLEARANCE`, `INTAKE_INCOMPLETE`.

Raise each with `scripts/state_manager.py flag --code … --severity … --evidence
<artifact> --source-url <portal>`.

A flag with no artifact is not reportable. If you have the fact but not the
evidence, re-run the lookup instead of flagging from memory.

## Re-runs

```bash
python3 app/scripts/state_manager.py snapshot --key <key>   # before writing
# … run checks …
python3 app/scripts/state_manager.py diff --key <key>
python3 app/scripts/state_manager.py summary --key <key>
```

`summary` writes `orders/<key>/precheck_summary.md` with the five required
sections and the disclaimer. Lead the chat handoff with **Changes Since Last
Check** whenever `diff` returns anything.

## Finish handoff format

```
PRE-CHECK COMPLETE — <address> (<order key>)
Changes Since Last Check: <n changes | first run>
Cleared: county tax (data as of …), MNSOS … , MCRO …
Alerts: <severity> — <flag> — <artifact path>
Not checked: <portal> — <reason>
Next: <draft/link per alert>
AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION. VERIFY ALL PUBLIC RECORDS DIRECTLY BEFORE CLOSING OR INSURING.
```

`PARTIAL — <portal> not checked` is a complete, acceptable answer. A false all-clear
is not.

## Stop conditions

- two consecutive CAPTCHAs/blocks/timeouts on one portal
- a login/payment wall (never authenticate, never pay)
- ambiguous parcel (multiple candidates and no unit/PID on the order)
- portal maintenance banner

All four → Stuck handoff with the exact click or question needed, then wait for
`continue`.
