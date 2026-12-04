# MCRO — Minnesota Court Records Online

- **Portal:** https://publicaccess.courts.state.mn.us/CaseSearch
- **Status:** 🟡 **recipe_unverified** — form fully mapped live 2026-12-04; result
  table unverified
- **Automated by:** `packs/mn/rpa/adapters/mcro_courts.json`

MCRO replaces MPA Remote. It covers state district court records; federal cases
are not here.

## Tabs

| Tab | Use it for |
| :--- | :--- |
| **Case Search** | party name, case number, citation, attorney |
| **Document Search** | by case number (public documents) |
| **Hearing Search** | upcoming hearings |
| **Judgment Search** | docketed money judgments by debtor name + satisfactions |

For a pre-check, **Case Search** plus **Judgment Search** is the pair that matters.

## Steps — person name

1. Open Case Search. Accept the Terms if prompted.
2. Tab: **Name** (`#MpaCaseSearchNameTypeTab`) → **Person**
   (`#MpaCaseSearchNameTypePersonTab`).
3. Fill `#LastName`, `#FirstName`, optionally `#MiddleName`. Leave `Soundex`
   (`#Soundex`) off unless the name is common with spelling variance.
4. Under **Additional Search Options** select the relevant case categories
   (`input[name="CaseCategoryKeys"]`), set **Court Locations** to the order's
   county (or statewide for a seller who may have moved), then submit.
5. Read the results table: case number, title, type, filed date, status.

## Steps — business name

Same tab flow, but choose **Business** (`#MpaCaseSearchNameTypeBusinessTab`). Use
this for LLC sellers instead of guessing at a member's personal name.

## Rules that matter

- The name search is **exact**. Wildcards (`Smith*`) work only after two
  characters, and `Sounds Like` cannot be combined with a wildcard. Run variants:
  with and without middle initial, and with/without middle name.
- **Common-name circuit breaker:** if filtered matches exceed 25 without a middle
  initial or DOB, stop and flag
  `COMMON NAME — MANUAL CLEARANCE REQUIRED (Recommend Seller Identity
  Affidavit)`. Do not read 25 cases looking for something interesting.
- Pending criminal cases do not appear on a defendant-name search by statute.
  Absence is not clearance, and criminal history is outside a title pre-check.
- Never summarize the merits of a case. Record number, type, date, status, county,
  and the screenshot; the examiner reads it.

## Evidence

Save a full-page screenshot of the filtered results and, for each relevant case,
the case-detail header. Record `data_as_of` as the search timestamp (MCRO shows
none).

## Failure modes

- Terms/Terms-and-Conditions overlay on first visit: accept once per session.
- Session timeout on long sessions: re-open the tab and re-run the search.
- Two consecutive failures → Stuck handoff. This is a court system; do not hammer
  it.
