# Minnesota Pack (`packs/mn/`)

Applies to every pre-check run where `jurisdictions.primary_state` is `MN`.
Read this before touching a county portal, MCRO, or MNSOS.

> `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION.`

## 1. What is free and public in Minnesota

| Source | What it answers | Cost | Login |
| :--- | :--- | :--- | :--- |
| 7-county metro tax portals (Hennepin, Ramsey, Dakota, Anoka, Washington, Scott, Carver) | taxes, values, owner/taxpayer of record, tax parcel description, land system | free | none |
| Remaining 80 counties | same questions, portal varies by county | free | none |
| **MCRO** (`publicaccess.courts.state.mn.us`) | civil, probate, dissolution, foreclosure, eviction, tax-warrant cases; judgments | free | none |
| **MNSOS** (`mblsportal.sos.mn.gov`) | entity existence and Active/In Good Standing | free | none |
| RecordEASE / paid title plants | recorded documents, full chain | **paid — never use** | account |

County *recorders* (deeds, mortgages) are a separate office from the *assessor/
taxpayer services* office. v1 reads tax/assessor data only; it never claims to
have read the record.

## 2. Abstract vs Torrens

- Hennepin prints **"Abstract or Torrens:"** on the parcel detail page — capture
  that exact value.
- Other counties rarely print it. Infer cautiously: a Torrens parcel usually has
  a **Certificate of Title** number or a "Registered Land Survey" style addition
  name. If you cannot tell, record `land_system: "Unknown"` and flag
  `LAND_SYSTEM_UNKNOWN`. Never guess.
- **Torrens** parcels with entity, trust, or estate parties: flag
  `TORRENS_EXAMINER_AWARENESS` — a County Examiner of Titles directive may be
  required for the transfer. That is information for the human examiner, not a
  clearance.
- **Abstract** parcels: the tax parcel description on the portal is the Auditor's
  *tax* description, not the legal description of record. Say so in the report.

## 3. Municipal assessments caveat (hard rule)

County tax rolls contain certified/levied amounts only. They do **not** contain
pending municipal special assessments, utility liens, or unpaid city invoices.

- Never write "no special assessments" based on county data.
- Raise `MUNICIPAL_ASSESSMENT_CHECK_REQUIRED` with
  `templates/municipal_assessment_request.md` as the follow-up for **any property
  inside an incorporated city**. `rails.municipal_assessment_cities` is a starter
  list of the largest cities, not an allow-list: a city missing from it has not
  been cleared, it has simply not been listed yet. Do not use the list to decide
  that a municipal check is unnecessary — only to sort work when several orders
  compete.
- The county page's "Total special assessments" line means assessments **already
  levied on the tax roll**, not pending ones. Quote the number and the date only.

## 4. MCRO rules

- Search **Person** names and **Business** names separately; the search is exact,
  so run variants: with middle initial, without, and `Soundex` for common names.
- Filter to relevant categories: civil/judgment, probate, dissolution,
  foreclosure/eviction, tax warrant, and (for sellers) bankruptcy if listed.
- **Common-name circuit breaker:** more than `rails.mcro_common_name_limit` (25)
  filtered matches without a middle initial or DOB →
  `COMMON NAME — MANUAL CLEARANCE REQUIRED (Recommend Seller Identity Affidavit)`.
  Stop inspecting individual cases at that point.
- Pending criminal cases do not appear on a defendant-name search. Absence of a
  result is not an all-clear, and criminal history is out of scope for a
  pre-check anyway.
- `Judgment Search` is the fast path for docketed money judgments and
  satisfactions. Prefer it over reading every civil case when the question is
  "is there a lien of record against this name".
- Record case number, case type, filing date, status, and the county, plus the
  screenshot. Never summarize a case's merits.

## 5. MNSOS rules

- Any party that is an LLC, corporation, trust, or other entity gets a standing
  check — sellers and buyers both.
- Capture the **exact** status string (`Active`, `Active / In Good Standing`,
  `Inactive`) and the file number. Do not paraphrase.
- Not found → flag `ENTITY_NOT_FOUND` and retry with `Contains` and `Status=
  Inactive` before concluding anything; a dissolved entity is still a party of
  record, and a name mismatch is common.
- Individuals need no MNSOS check.

## 6. Flags this pack raises

| Code | Meaning | Severity |
| :--- | :--- | :--- |
| `OWNER_MISMATCH` | owner/taxpayer of record differs from the seller on the order | high |
| `TAX_DELINQUENT` | prior-year taxes due, or current installment unpaid past its due date | high |
| `PENALTY_ACCRUING` | penalty/interest on the tax-due page is non-zero | medium |
| `MULTIPLE_PARCELS` | more than one parcel ID, or split Abstract/Torrens parcels | medium |
| `LAND_SYSTEM_UNKNOWN` | could not determine Abstract vs Torrens | low |
| `TORRENS_EXAMINER_AWARENESS` | Torrens parcel with entity/trust/estate party | medium |
| `MUNICIPAL_ASSESSMENT_CHECK_REQUIRED` | city may hold pending assessments not on the county roll | medium |
| `ENTITY_INACTIVE` / `ENTITY_NOT_FOUND` | MNSOS standing problem | high |
| `MCRO_MATCH_REVIEW` | relevant case(s) found — human must read them | high |
| `MCRO_COMMON_NAME_CLEARANCE` | too many name matches to triage | high |
| `HOMESTEAD_MISMATCH` | homestead status inconsistent with the intended use | low |
| `INTAKE_INCOMPLETE` | missing HOA contact, payoff, marital/spousal info | low |

## 7. Coverage and honesty

`counties.json` has three tiers: `automated` (verified end-to-end — currently
Hennepin), `recipe_unverified` (portal and inputs confirmed live, selectors need
one recorded session), and `manual` (80 counties, no automation yet).

Never present a `recipe_unverified` or `manual` result as an automated check, and
never present an unchecked portal as clear. `PARTIAL — <portal> not checked` is
the correct output when a portal blocks you.
