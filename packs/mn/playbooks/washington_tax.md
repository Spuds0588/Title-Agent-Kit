# Washington County — tax & parcel pre-check

- **Portal:** https://mn-washington.publicaccessnow.com/ (reached from
  https://washingtoncountymn.gov/PayPropertyTax, which 302-redirects here)
- **Vendor:** Aumentum **TaxSearch**
- **Status:** 🟡 **recipe_unverified** — banner, field and button confirmed live
  2026-12-04; no valid PIN was available to complete a lookup
- **Automated by:** `packs/mn/rpa/adapters/washington_tax.json`

## Steps

1. Open the portal. Dismiss the cookie banner with **Accept** (`#btn-accept`) —
   the Reject button is adjacent and easy to hit by accident.
2. Enter the **Parcel ID (PIN)** in the single search field
   (`input[name="ParcelID"]`). Format `11.022.33.44.0001`; dots optional.
3. Click the button whose `title="Search"`. It is **disabled until the field has
   a value**, so a click that does nothing means the value never committed.
4. From the results, choose the PIN to open the tax detail, then read owner,
   address, values, tax and any prior-year lines.

## Data freshness

The TaxSearch screen shows no freshness timestamp. Record the retrieval date and
state that no timestamp was published.

## Gotchas

- This is a DNN/ASP.NET app: navigation is postback-driven, so a "click" must be
  a real click in a real browser. Direct POST replay is out of scope.
- Checkout is for paying taxes. **Never** enter payment information; the kit does
  not pay taxes.
- If the PIN from the order is missing, do not guess: emit a Stuck handoff and
  ask for the PIN or the county's address-search route.
