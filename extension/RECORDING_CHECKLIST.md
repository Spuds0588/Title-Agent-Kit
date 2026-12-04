# Portal recording checklist

The kit already automates what it could verify on its own:

| Portal | Status | Action needed from you |
|---|---|---|
| Hennepin tax + taxes due | ✅ automated (deep links, verified) | none |
| MNSOS entity search | ✅ automated (GET search, verified) | none |
| Ramsey (Beacon) | 🟡 inputs + results known, detail page unknown | **record once** |
| Anoka (GCS Public Access) | 🟡 inputs known, portal was down 2026-12-04 | **record once** |
| Scott (GCS PropertyInfo) | 🟡 inputs known, results unknown | **record once** |
| Washington (Aumentum) | 🟡 inputs known, no valid PIN to test | **record once** |
| MCRO case search | 🟡 form mapped, results table unknown | **record once** |
| Dakota (Esri GIS) | 🟠 suggestion widget only | record if you have 2 minutes |
| Carver (Esri GIS) | 🟠 suggestion widget only | record if you have 2 minutes |
| 80 outstate counties | ⬜ manual cards | record any county you use often |

## How to record one portal (about two minutes)

1. `chrome://extensions` → Developer mode → **Load unpacked** → `app/extension/`
2. Open the portal.
3. Extension → **Start recording** (badge shows REC).
4. Do one real lookup on a **public landmark**, not a client file:
   - Hennepin: `22-029-24-42-0128` (350 5th St N, Minneapolis)
   - Ramsey: `15 Kellogg Blvd W, Saint Paul`
   - Anoka: `2100 3rd Ave, Anoka` (county government center)
   - Washington: any parcel you already know
   - Scott/Dakota/Carver: their government center
   - MCRO: `Target Corporation` (business) or a county name
   - MNSOS: `Target Corporation`
5. Open the parcel, expand the tax/value section, **stop recording while the
   results page is on screen** — stopping captures that page's labels.
6. **Download .json**, then run one command:

   ```bash
   python3 scripts/recording_to_adapter.py --recording <file>.json --county <County> \
       --merge packs/mn/rpa/adapters/<county>_tax.json \
       --write packs/mn/rpa/adapters/<county>_tax.json
   ```

   It prints the steps it built, the labels it inferred, and anything it refused
   to guess (`ISSUE` lines). Fix those, run `python3 scripts/validate.py`, then
   one real lookup, then add a baseline and run
   `scripts/verify_live_adapters.py --only <adapter>`.

   No adapter yet for that county? Drop `--merge`/`--write` and the command prints
   a draft plus the exact next steps.

## Per-portal notes

### Ramsey — beacon.schneidercorp.com
- Click **Agree** on the terms dialog first; record that click.
- Record: address search → results row → property page → tax section.
- Needed labels: Parcel ID, Owner, Property Address, Tax Year, Total Tax,
  Torrens (if shown).

### Anoka — prtpublicweb.co.anoka.mn.us
- Accept the disclaimer (`#btAgree`) as your first recorded click.
- If you see *"The System is currently unavailable due to maintenance"*, stop —
  that is a county outage, not a selector problem, and it was observed all day
  on 2026-12-04.
- Record: Basic Search by Parcel ID → result row → tax tab.

### Scott — www2.co.scott.mn.us
- Not `scottcountymn.gov`; the records portal is the `www2` host.
- Record: Property ID search → result → tax/valuation section.

### Washington — mn-washington.publicaccessnow.com
- Accept the cookie banner (`#btn-accept`).
- PIN format `11.022.33.44.0001`; the Search button stays disabled until the
  field has a value, so record a real click.

### MCRO — publicaccess.courts.state.mn.us
- Record a **Business** name search (least PII), then a Person search if you
  want both shapes.
- Select relevant case categories before searching so the recipe captures the
  filter, not just the name.

### Dakota / Carver — Esri apps
- The search box is a suggestion combobox: type, pause, click the suggestion,
  then open the info panel. That click is the step the automation is missing.

## What to send back

For each portal you record:

- the `.json` export
- the parcel/address/entity you used
- one sentence on anything surprising (a modal, a redirect, a CAPTCHA)

That is enough to turn the recipe into a verified adapter. The converter does the
JSON work; a human still confirms the labels and the live verifier still has to
pass before the adapter counts as automated.
