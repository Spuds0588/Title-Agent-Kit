# Ramsey County — tax & parcel pre-check

- **Portal:** https://beacon.schneidercorp.com/application.aspx?app=RamseyCountyMN&PageType=Search
- **Vendor:** Schneider Geospatial **Beacon**
- **Status:** 🟡 **recipe_unverified** — URL, terms modal, search and results list
  confirmed live 2026-12-04; detail-page selectors need one recorded session
- **Automated by:** `packs/mn/rpa/adapters/ramsey_tax.json`

## Steps

1. Open the portal.
2. **Click "Agree" on the Terms and Conditions dialog.** It is a modal; nothing
   on the page is clickable until it is dismissed. This is also why the host
   returns HTTP 403 to plain requests: it is a WAF plus a session modal, not an
   outage.
3. Search by **address**:
   - Full address box: `#ctlBodyPane_ctl01_ctl01_txtAddress`, then
     `#ctlBodyPane_ctl01_ctl01_btnSearch`.
   - Split address: street number `…txtStreetNumber`, street name
     `…txtStreetName`, then **`#ctlBodyPane_ctl01_ctl01_btnSplitAddresssSearch`**
     — the id really does have three s's. Do not "fix" it in a recipe.
   - Parcel: `#ctlBodyPane_ctl02_ctl01_txtParcelID` +
     `#ctlBodyPane_ctl02_ctl01_btnSearch` (delimiters optional).
4. Results open at `PageTypeID=3` with a Parcel ID / Owner / Property Address
   list. Click the parcel row to open the property page.
5. Read the property page's labelled fields: Parcel ID, Owner, Property Address,
   Tax Year, Total Tax, Assessed Value.

## Data freshness

The footer shows **`Last Data Upload: MM/DD/YYYY, h:mm:ss AM`**. Use it as
`data_as_of`.

## Sample landmark used for verification

`15 Kellogg Blvd W, Saint Paul` → parcel `062822130220`, owner `RAMSEY COUNTY
(OWNER)`. Reuse this for canary tests; it is a public building, zero PII.

## Gotchas

- If the terms dialog reappears on a later page, dismiss it again; Beacon serves
  it per session.
- The address box is an autocomplete. Typing without committing can leave the
  field empty — verify the value took before clicking Search.
- Beacon's "Mailing Label Generator" and export tools are bulk-export features.
  Do not use them: one parcel per human-triggered lookup.
