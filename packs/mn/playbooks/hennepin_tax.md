# Hennepin County — tax & parcel pre-check

- **Portal:** https://www16.co.hennepin.mn.us/pins/
- **Vendor:** county in-house ("PINS")
- **Status:** ✅ **automated** — recipe verified end-to-end 2026-12-04
- **Automated by:** `packs/mn/rpa/adapters/hennepin_tax.json` (+ `hennepin_tax_due.json`)

## Fast path — parcel ID (preferred)

The detail page is deep-linkable, so there is no form to fill:

```
https://www16.co.hennepin.mn.us/pins/pidresult.jsp?pid=<13-digit PID, no dashes>
```

A PID of `22-029-24-42-0128` becomes `2202924420128`.

## Address path (no PID on the order)

1. Open https://www16.co.hennepin.mn.us/pins/?articleId=by_address
2. In the **Search by address** panel: `house` = house number only (`350`),
   `street` = street name only (`5th`, not `5th St S`).
3. Click **Search**. Results are a list at `/pins/addrresult.jsp`; each row links
   to `pidresult.jsp?pid=…`. Condos return many units — pick the unit on the
   order, or emit a Stuck handoff listing the candidates.

## Fields to capture from the detail page

| Field | Label on page |
|---|---|
| property_id | `Property ID number:` |
| property_address | `Address:` |
| municipality | `Municipality:` |
| school_district, watershed, construction_year | same-named labels |
| owner_name | `Owner name:` |
| taxpayer_name_and_address | `Taxpayer name and address:` (3 lines: name / care-of / city state zip) |
| addition_name, lot, block, parcel_size, metes_and_bounds | tax parcel description block |
| **land_system** | `Abstract or Torrens:` — prints `TORRENS` or `ABSTRACT` |
| estimated_market_value, taxable_market_value | value summary |
| total_net_tax, total_special_assessments, total_tax | value & tax summary |
| data_as_of | page note: database updated daily Mon–Fri ~9:15 pm CT |

## Delinquency (separate page — do not skip)

```
https://www16.co.hennepin.mn.us/taxpayments/taxesdue.jsp?pid=<PID>
```

- Capture every installment line, `Penalty through month end`, `Total payable`,
  `Total Due`.
- The page states the answer in words: **"There are no prior year taxes due on
  this property."** Quote that sentence. If prior-year amounts are listed, raise
  `TAX_DELINQUENT`.
- Homestead status is appended to the property-ID line (`NON - HOMESTEAD`).
- A penalty with a zero balance means it was paid late, not that it is
  delinquent today.

## Gotchas

- The tax-parcel description is the Auditor's *tax* description, not the legal
  description of record. Say so in the report.
- `Total special assessments` is levied assessments only — never a statement
  about pending city assessments. Minneapolis always needs
  `MUNICIPAL_ASSESSMENT_CHECK_REQUIRED`.
- City Hall and other municipal buildings sit in condo-style PID ranges; a
  landmark canary should expect many results.
- Recorder documents are a different Hennepin system and are out of scope.
