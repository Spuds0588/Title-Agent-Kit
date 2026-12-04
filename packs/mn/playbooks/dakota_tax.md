# Dakota County — tax & parcel pre-check

- **Portal:** https://gis.co.dakota.mn.us/PropertyInformation/?views=-Property-Information-
- **Vendor:** Esri Experience Builder (county GIS, WebGL)
- **Status:** 🟠 **partial automation** — page confirmed live 2026-12-04, search
  requires picking a suggestion, extraction unverified
- **Automated by:** `packs/mn/rpa/adapters/dakota_tax.json` (partial)

## Why this one is hard

The public page is a **mapping application**, not a record page. The search box
("Address or Parcel ID") is a suggestion combobox; pressing Enter does nothing
until a suggestion is chosen, and the data then appears in a side panel rendered
by JavaScript. There is no deep-linkable parcel page.

## Steps (human or browser MCP)

1. Open the portal. Dismiss the accessibility notice (`OK`).
2. Type the **parcel ID** (preferred) or the full address into the search box.
3. **Pick the suggestion** from the dropdown — this is the step automation misses.
4. Read the *Property Information* panel: owner, address, parcel ID, tax year,
   values, taxes.
5. Save a screenshot of the panel. There is no PDF.

## Data freshness

None displayed. Record the retrieval date and time and say "no freshness
timestamp published" in the report.

## Gotchas

- WebGL2 is required; a headless browser without GPU support may render nothing
  even though the page loads. If the panel is blank, that is a Stuck handoff, not
  an empty result.
- Paid **RecordEASE** (`lmrs.co.dakota.mn.us`) is a separate commercial product —
  never use it.
- Dakota's own site warns that data is for reference only and may lag the
  assessor's certified records.
