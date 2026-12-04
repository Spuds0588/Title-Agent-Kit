# Scott & Carver counties — tax & parcel pre-check

Both are `recipe_unverified` (confirmed live 2026-12-04). Scott is a GCS records
portal; Carver is an Esri map application. Neither should be reported as an
automated all-clear.

## Scott County

- **Portal:** https://www2.co.scott.mn.us/propertyinfo/searchpropertyinfo_criteria.aspx
- **Not** `scottcountymn.gov` — that is the county's main site, not the records
  portal.
- **Vendor:** GCS **PropertyInfo** (same family as Anoka)

### Steps

1. Open the portal.
2. Search one of two ways:
   - **Property ID:** `#piPID`
   - **Address:** `#piHouseNo` + `#piStreet`, then click **Search**
     (`#searchPropInfo`, an anchor, not a button)
3. Read owner, address, values, tax detail and the tax statement links.
4. Scott states records update **weekly**; the results default to the current
   payable year.

### Gotchas

- Do **not** include the street type in `#piStreet` ("Drive", "Avenue") — the
  county's own instructions say so, and including it fails the search.
- Scott's disclaimer prohibits mining/automated extraction. One parcel per
  human-triggered lookup only; no pagination, no exports.
- Confession-of-judgment contracts: the county says delinquent amounts must be
  confirmed with taxation staff by phone.

## Carver County

- **Portal:** https://gis.carvercountymn.gov/property/
- **Vendor:** Esri (county GIS, WebGL)

### Steps

1. Open the app and click **Agree** on the disclaimer.
2. Search by **property ID** (e.g. `300502780`), address, or addition name in the
   Esri search bar, then **pick a suggestion** from the dropdown.
3. The Results pane shows taxpayer, tax parcel attributes, current-year and
   prior-year tax data.
4. Use **View Tax Summary** for the tax detail and **Property Report Card** for a
   printable summary (the closest thing to an artifact here).

### Gotchas

- `?page=Map&PID=<id>` loads the app on that parcel context but does **not**
  auto-select it; a human still has to confirm the suggestion.
- The app needs WebGL2. A blank map/panel is a rendering failure, not an empty
  parcel.
- LandShark (recorded documents) is a separate system and is out of scope.
