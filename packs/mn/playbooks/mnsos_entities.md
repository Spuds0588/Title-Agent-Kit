# MNSOS — Minnesota Secretary of State entity standing

- **Portal:** https://mblsportal.sos.mn.gov/Business/Search
- **Status:** ✅ **automated** — deep-link search and selectors verified live
  2026-12-04
- **Automated by:** `packs/mn/rpa/adapters/mnsos_entities.json`

## Fast path — plain GET, no form needed

```
https://mblsportal.sos.mn.gov/Business/BusinessSearch?BusinessName=<name>&IncludePriorNames=False&Status=Active&Type=Contains
```

`Type` accepts `BeginsWith` or `Contains`. `Status` accepts `Active` or
`Inactive`. Swap `Status=Inactive` to distinguish "dissolved" from "never
existed".

## Reading the result

The results table is `table.table-hover.selectable`. For the first row:

| Field | Selector | Sample |
|---|---|---|
| name | `tr:nth-child(2) strong` | `Target Corporation` |
| status | `tr:nth-child(2) small > div.row:nth-child(2) > div:nth-child(1) span` | `Active` |
| type | `… > div:nth-child(2) span` | `Business Corporation (Domestic)` |
| name type | `… > div:nth-child(3) span` | `Minnesota Business Name` |
| details link | `tr:nth-child(2) a` | `/Business/SearchDetails?filingGuid=…` |

On the details page, labelled lines give **Status** (`Active / In Good
Standing`), **File Number**, **Filing Date**, **Renewal Due Date**,
**Registered Office Address**, **Registered Agent(s)**, **Chief Executive
Officer**, and **Principal Executive Office Address**.

## Rules

- Capture the status **exactly** — `Active` and `Active / In Good Standing` are
  different strings and mean different things to an examiner.
- An entity is a party; check **sellers and buyers**.
- Not found → `ENTITY_NOT_FOUND`, then retry with `Contains` and with
  `Status=Inactive` before concluding. Name variants (LLC vs L.L.C., ampersand vs
  "and", former names) cause most false negatives.
- Never use the "order copies" / certificate features — they cost money.
- Do not infer authority from a name match alone: two similarly named entities
  can exist, and the file number is the tie-breaker.

## Evidence

Screenshot the results row (name + status) and, when it matters, the details page
header. Record `data_as_of` as the retrieval timestamp — MNSOS shows no freshness
date.
